"""Ingestão (EL): ficheiros, bases de dados e APIs → camada raw.

Na camada raw tudo é guardado como texto, tal como chegou: nada se perde (zeros à esquerda, formatos) e uma mudança
de tipo na origem não quebra o carregamento. A tipagem acontece depois, na limpeza (staging).
"""
from __future__ import annotations

import hashlib
import io
import ipaddress
import json
import re
import socket
import time
import unicodedata
from urllib.parse import urljoin, urlparse

import pandas as pd

from . import config, crypto, db, meta

FILE_TYPES = ["csv", "tsv", "txt", "xlsx", "xlsm", "json", "geojson", "parquet"]
MODES = {"replace": "Substituir tudo", "append": "Acrescentar", "upsert": "Atualizar por chave (upsert)"}
DB_DRIVERS = {"postgres": "postgresql+psycopg", "postgresql": "postgresql+psycopg", "mysql": "mysql+pymysql",
              "mariadb": "mysql+pymysql", "mssql": "mssql+pymssql", "sqlserver": "mssql+pymssql"}


class IngestError(ValueError):
    pass


# ----------------------------------------------------------------------------- nomes
def snake(name: object) -> str:
    s = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode()
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s)
    s = re.sub(r"[^a-zA-Z0-9]+", "_", s).strip("_").lower()[:50]
    if not s:
        return "coluna"
    return f"c_{s}" if s[0].isdigit() else s


def unique_names(cols) -> list[str]:
    seen: dict[str, int] = {}
    out = []
    for c in cols:
        b = snake(c)
        n = b
        while n in seen:
            seen[b] += 1
            n = f"{b}_{seen[b]}"
        seen[n] = 1
        out.append(n)
    return out


# ----------------------------------------------------------------------------- ficheiros
def decode(data: bytes) -> tuple[str, str]:
    for enc in ("utf-8-sig",):
        try:
            return data.decode(enc), "utf-8"
        except UnicodeDecodeError:
            pass
    from charset_normalizer import from_bytes

    best = from_bytes(data[:200_000]).best()
    enc = best.encoding if best else "cp1252"
    # ficheiros portugueses de Excel são quase sempre cp1252; o detetor confunde-os com outras páginas de código
    if enc not in ("utf_16", "utf_16_le", "utf_16_be", "utf_32"):
        enc = "cp1252"
    return data.decode(enc, errors="replace"), enc


def sniff_sep(text: str) -> str:
    lines = [ln for ln in text.splitlines()[:30] if ln.strip()]
    best, score = ",", 0.0
    for sep in (";", "\t", "|", ","):
        counts = [len(re.sub(r'"[^"]*"', "", ln).split(sep)) - 1 for ln in lines]
        if not counts or counts[0] == 0:
            continue
        s = sum(c == counts[0] for c in counts) / len(counts) + min(counts[0], 20) / 100
        if s > score:
            best, score = sep, s
    return best


def sheets(data: bytes) -> list[str]:
    return pd.ExcelFile(io.BytesIO(data), engine="openpyxl").sheet_names


def _json_records(obj, path: str = "") -> pd.DataFrame:
    for part in [p for p in (path or "").split(".") if p]:
        try:
            obj = obj[int(part)] if isinstance(obj, list) else obj[part]
        except (KeyError, IndexError, ValueError, TypeError) as exc:
            raise IngestError(f"O caminho JSON {path!r} não existe na resposta.") from exc
    if isinstance(obj, dict) and obj.get("type") == "FeatureCollection":
        rows = []
        for f in obj.get("features", []):
            g = f.get("geometry") or {}
            row = dict(f.get("properties") or {})
            pts = _points(g.get("coordinates"))
            if pts:
                row["longitude"] = sum(p[0] for p in pts) / len(pts)
                row["latitude"] = sum(p[1] for p in pts) / len(pts)
            row["geometria"] = json.dumps(g)
            rows.append(row)
        return pd.DataFrame(rows)
    if isinstance(obj, dict):
        lists = [k for k, v in obj.items() if isinstance(v, list) and v and isinstance(v[0], dict)]
        if len(lists) == 1:
            obj = obj[lists[0]]
        else:
            obj = [obj]
    if isinstance(obj, list) and obj and not isinstance(obj[0], dict):
        # respostas tipo Banco Mundial: [metadados, [registos]] — ou lista simples de valores
        inner = [x for x in obj if isinstance(x, list) and x and isinstance(x[0], dict)]
        obj = inner[0] if inner else [{"valor": x} for x in obj]
    elif isinstance(obj, list) and len(obj) == 2 and isinstance(obj[1], list) and obj[1] and isinstance(obj[1][0], dict):
        obj = obj[1]
    return pd.json_normalize(obj, sep="_")


def _points(c) -> list:
    if not isinstance(c, list) or not c:
        return []
    if isinstance(c[0], (int, float)):
        return [c]
    return [p for x in c for p in _points(x)]


def parse_file(data: bytes, filename: str, *, sheet: str | int = 0, sep: str | None = None, json_path: str = "",
               skip_rows: int = 0) -> pd.DataFrame:
    if len(data) > config.MAX_UPLOAD_MB * 1024 * 1024:
        raise IngestError(f"Ficheiro com mais de {config.MAX_UPLOAD_MB} MB.")
    ext = filename.rsplit(".", 1)[-1].lower()
    try:
        if ext in ("csv", "tsv", "txt"):
            text, _ = decode(data)
            text = "\n".join(text.splitlines()[skip_rows:]) if skip_rows else text
            df = pd.read_csv(io.StringIO(text), sep=sep or ("\t" if ext == "tsv" else sniff_sep(text)), dtype=str,
                             keep_default_na=False, na_values=[""], skip_blank_lines=True, nrows=config.MAX_ROWS + 1)
        elif ext in ("xlsx", "xlsm"):
            df = pd.read_excel(io.BytesIO(data), sheet_name=sheet, dtype=object, skiprows=skip_rows, engine="openpyxl",
                               keep_default_na=False, na_values=[""], nrows=config.MAX_ROWS + 1)
        elif ext in ("json", "geojson"):
            text, _ = decode(data)
            try:
                obj = json.loads(text)
            except json.JSONDecodeError:  # JSON Lines
                obj = [json.loads(ln) for ln in text.splitlines() if ln.strip()]
            df = _json_records(obj, json_path)
        elif ext == "parquet":
            df = pd.read_parquet(io.BytesIO(data))
        else:
            raise IngestError(f"Formato não suportado: .{ext}")
    except IngestError:
        raise
    except Exception as exc:  # noqa: BLE001 — mensagem legível para o utilizador
        raise IngestError(f"Não foi possível ler {filename}: {str(exc)[:200]}") from exc
    df = df.dropna(how="all").dropna(axis=1, how="all")
    _limit(df)
    return df


def _limit(df: pd.DataFrame) -> None:
    if len(df) > config.MAX_ROWS:
        raise IngestError(f"Mais de {config.MAX_ROWS:,} linhas. Filtre na origem ou aumente MAX_ROWS.".replace(",", " "))


# ----------------------------------------------------------------------------- API HTTP
def _check_host(url: str) -> None:
    """Bloqueia endereços internos (SSRF), salvo ALLOW_PRIVATE_HOSTS=1."""
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise IngestError("O endereço tem de começar por http:// ou https://.")
    if config.ALLOW_PRIVATE_HOSTS:
        return
    try:
        infos = socket.getaddrinfo(p.hostname, None)
    except socket.gaierror as exc:
        raise IngestError(f"Não foi possível resolver {p.hostname}.") from exc
    if any(not ipaddress.ip_address(i[4][0].split("%")[0]).is_global for i in infos):
        raise IngestError("Endereço interno bloqueado por segurança (ALLOW_PRIVATE_HOSTS=1 para permitir).")


def http_get(url: str, headers: dict | None = None, params: dict | None = None) -> tuple[bytes, str]:
    import requests

    headers = {"User-Agent": f"{config.APP_NAME}/{config.APP_VERSION}", **(headers or {})}
    origin = urlparse(url).netloc
    for _ in range(5):
        _check_host(url)
        with requests.get(url, headers=headers, params=params, timeout=30, allow_redirects=False, stream=True) as r:
            if r.is_redirect:
                url, params = urljoin(url, r.headers["Location"]), None
                if urlparse(url).netloc != origin:  # não enviar credenciais a outro domínio
                    headers = {k: v for k, v in headers.items() if k == "User-Agent"}
                continue
            r.raise_for_status()
            buf, limit = bytearray(), config.MAX_UPLOAD_MB * 1024 * 1024
            for chunk in r.iter_content(65536):
                buf += chunk
                if len(buf) > limit:
                    raise IngestError(f"Resposta com mais de {config.MAX_UPLOAD_MB} MB.")
            return bytes(buf), r.headers.get("Content-Type", "")
    raise IngestError("Demasiados redirecionamentos.")


def fetch_api(cfg: dict, secret: str = "") -> pd.DataFrame:
    headers = {cfg.get("auth_header") or "Authorization": secret} if secret else {}
    pages, frames = max(1, int(cfg.get("max_pages") or 1)), []
    total = 0
    for i in range(pages):
        params = {cfg["page_param"]: int(cfg.get("page_start", 1)) + i} if cfg.get("page_param") else None
        data, ctype = http_get(cfg["url"], headers, params)
        fmt = cfg.get("format") or "auto"
        if fmt == "auto":
            ext = urlparse(cfg["url"]).path.rsplit(".", 1)[-1].lower()
            fmt = ext if ext in FILE_TYPES else "csv" if "csv" in ctype else "json"
        df = parse_file(data, f"api.{fmt}", json_path=cfg.get("json_path", ""))
        if df.empty:
            break
        frames.append(df)
        total += len(df)
        if total > config.MAX_ROWS or not cfg.get("page_param"):
            break
    out = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    _limit(out)
    return out


# ----------------------------------------------------------------------------- bases de dados externas
def _sa_url(dsn: str):
    from sqlalchemy.engine import make_url

    try:
        u = make_url(dsn.strip())
    except Exception as exc:
        raise IngestError("Connection string inválida. Exemplo: postgresql://utilizador:senha@servidor:5432/base") from exc
    base = u.drivername.split("+")[0]
    if base not in DB_DRIVERS:
        raise IngestError(f"Motor não suportado: {base}. Suportados: PostgreSQL, MySQL/MariaDB, SQL Server.")
    return u.set(drivername=DB_DRIVERS[base])


def _engine(dsn: str):
    import sqlalchemy as sa

    url = _sa_url(dsn)
    args = {"login_timeout": 10} if url.drivername.startswith("mssql") else {"connect_timeout": 10}
    return sa.create_engine(url, poolclass=sa.pool.NullPool, connect_args=args)


def _clean_error(exc: Exception, dsn: str) -> str:
    """Remove a senha das mensagens de erro."""
    msg = str(getattr(exc, "orig", None) or exc)
    pwd = _sa_url(dsn).password
    return (msg.replace(str(pwd), "***") if pwd else msg)[:300]


def list_external_tables(dsn: str) -> list[str]:
    import sqlalchemy as sa

    url = _sa_url(dsn)
    try:
        eng = _engine(dsn)
        insp = sa.inspect(eng)
        skip = {"information_schema", "pg_catalog", "pg_toast", "mysql", "performance_schema", "sys"}
        schemas = [url.database] if "mysql" in url.drivername else [s for s in insp.get_schema_names() if s not in skip]
        return [f"{s}.{t}" for s in schemas for t in insp.get_table_names(schema=s) + insp.get_view_names(schema=s)][:500]
    except Exception as exc:  # noqa: BLE001
        raise IngestError(f"Ligação falhou: {_clean_error(exc, dsn)}") from exc


def fetch_db(cfg: dict, dsn: str, watermark: str | None = None) -> pd.DataFrame:
    import sqlalchemy as sa
    import sqlglot
    from sqlglot import exp

    url = _sa_url(dsn)
    dialect = {"postgresql": "postgres", "mysql": "mysql", "mssql": "tsql"}[url.drivername.split("+")[0]]
    sql = cfg["query"].strip().rstrip(";")
    try:
        stmts = sqlglot.parse(sql, read=dialect)
    except sqlglot.errors.SqlglotError as exc:
        raise IngestError(f"SQL inválido: {str(exc)[:200]}") from exc
    if len(stmts) != 1 or not isinstance(stmts[0], (exp.Select, exp.SetOperation)) or \
            any(isinstance(n, (exp.Insert, exp.Update, exp.Delete, exp.Into, exp.Drop, exp.Create)) for n in stmts[0].walk()):
        raise IngestError("A origem só aceita uma instrução SELECT.")
    params = {}
    if ":watermark" in sql:
        params["watermark"] = watermark or cfg.get("watermark_start") or "1900-01-01"
    try:
        eng = _engine(dsn)
        with eng.connect() as con:
            if dialect == "postgres":
                con.execute(sa.text("SET TRANSACTION READ ONLY"))
                con.execute(sa.text("SET LOCAL statement_timeout = 300000"))
            res = con.execution_options(stream_results=True).execute(sa.text(sql), params)
            rows = res.fetchmany(config.MAX_ROWS + 1)
            df = pd.DataFrame(rows, columns=list(res.keys()), dtype=object)
    except Exception as exc:  # noqa: BLE001
        raise IngestError(f"Consulta à origem falhou: {_clean_error(exc, dsn)}") from exc
    _limit(df)
    return df


# ----------------------------------------------------------------------------- carregamento em raw
def _to_text(v):
    if v is None or v is pd.NaT:
        return None
    if isinstance(v, str):
        return v if v != "" else None
    if isinstance(v, (list, dict, tuple, set)):
        return json.dumps(v, ensure_ascii=False, default=str)
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        return str(v)
    if isinstance(v, (bytes, memoryview)):
        return bytes(v).hex()
    if hasattr(v, "isoformat"):
        s = v.isoformat(sep=" ") if hasattr(v, "hour") and hasattr(v, "year") else v.isoformat()
        return s[:-9] if s.endswith(" 00:00:00") else s
    if hasattr(v, "item"):
        v = v.item()
    if isinstance(v, float) and v.is_integer() and abs(v) < 1e15:
        return str(int(v))
    return str(v)


def to_raw(df: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame(index=range(len(df)))
    for i, col in enumerate(unique_names(df.columns)):
        out[col] = pd.Series([_to_text(v) for v in df.iloc[:, i]], dtype=object)
    return out


def file_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def already_loaded(name: str, h: str) -> bool:
    b = meta.batches(name)
    return not b.empty and h in set(b["file_hash"].dropna())


def load(name: str, df: pd.DataFrame, mode: str = "replace", keys: list[str] | None = None, h: str = "") -> dict:
    """Carrega para raw.<name>. Tudo ou nada (uma transação). Acompanha colunas novas ou em falta."""
    db.ident(name)
    keys = [snake(k) for k in keys or []]
    raw = to_raw(df)
    notes: list[str] = []
    if raw.empty:
        if mode == "replace":
            raise IngestError("A origem devolveu 0 linhas: a tabela existente foi mantida.")
        return {"rows": 0, "note": "sem linhas novas"}
    if mode == "upsert":
        if not keys or any(k not in raw.columns for k in keys):
            raise IngestError("O modo upsert precisa de colunas-chave que existam na origem.")
        if raw[keys].isna().any(axis=None):
            raise IngestError("Há chaves vazias na origem: corrija-as ou use outro modo.")
        before = len(raw)
        raw = raw.drop_duplicates(subset=keys, keep="last")
        if len(raw) < before:
            notes.append(f"{before - len(raw)} chaves repetidas na origem (ficou a última)")
    batch = meta.new_id()
    raw["_batch_id"], raw["_loaded_at"] = batch, meta.now().isoformat(sep=" ")
    with db.tx() as c:
        exists = db.table_exists("raw", name, c)
        if exists:
            old = [x for x, _ in db.columns("raw", name, c)]
            new_cols, gone = [x for x in raw.columns if x not in old], [x for x in old if x not in raw.columns]
            if new_cols:
                notes.append("colunas novas: " + ", ".join(new_cols))
            if gone:
                notes.append("colunas em falta: " + ", ".join(gone))
        if not exists or mode == "replace":
            db.create_from_df(c, "raw", name, raw.astype(object))
        else:
            for col in new_cols:
                c.exec(f"ALTER TABLE {db.fq('raw', name)} ADD COLUMN {db.q(col)} TEXT")
            if mode == "upsert":
                tmp = f"wap__{name}"
                db.create_from_df(c, "raw", tmp, raw[keys].astype(object))
                cond = " AND ".join(f"n.{db.q(k)} = o.{db.q(k)}" for k in keys)
                c.exec(f"DELETE FROM {db.fq('raw', name)} AS o WHERE EXISTS (SELECT 1 FROM {db.fq('raw', tmp)} AS n WHERE {cond})")
                c.exec(f"DROP TABLE {db.fq('raw', tmp)}")
            db.insert_df(c, "raw", name, raw)
        note = "; ".join(notes)
        c.exec("INSERT INTO meta.batches VALUES (?, ?, ?, ?, ?, ?)", (batch, name, h, len(raw), meta.now(), note))
    return {"rows": len(raw), "note": note, "batch": batch}


def refresh(src: dict, retries: int = 3) -> dict:
    """Volta a extrair uma origem de base de dados ou API (usado no pipeline e no cron)."""
    secret = crypto.reveal(src.get("secret"))
    last: Exception | None = None
    for attempt in range(retries):
        try:
            if src["kind"] == "db":
                df = fetch_db(src["config"], secret, src.get("watermark_val"))
            elif src["kind"] == "api":
                df = fetch_api(src["config"], secret)
            else:
                raise IngestError("As origens de ficheiro atualizam-se carregando um novo ficheiro.")
            break
        except (OSError, IngestError) as exc:  # requests.* herda de OSError
            last = exc
            permanent = isinstance(exc, IngestError) and not any(w in str(exc) for w in ("Ligação", "falhou"))
            code = getattr(getattr(exc, "response", None), "status_code", None)
            if permanent or (code and 400 <= code < 500 and code != 429) or attempt == retries - 1:
                raise
            time.sleep(2 ** attempt)
    else:  # pragma: no cover
        raise last  # type: ignore[misc]
    res = load(src["name"], df, src["mode"], src["keys"])
    wm = src.get("watermark_col")
    if wm and not df.empty:
        col = next((x for x in df.columns if snake(x) == snake(wm)), None)
        if col is None:
            raise IngestError(f"A coluna de marca incremental {wm!r} não vem na consulta.")
        top = df[col].dropna()
        if len(top):
            with db.tx() as c:
                c.exec("UPDATE meta.sources SET watermark_val = ? WHERE name = ?", (_to_text(top.max()), src["name"]))
    return res
