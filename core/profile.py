"""Perfil dos dados: deteta tipos, formatos, duplicados, dados pessoais e sugere uma receita de limpeza."""
from __future__ import annotations

import re

import numpy as np
import pandas as pd

NULLS = {"", "na", "n/a", "n.a.", "nan", "null", "none", "-", "--", "s/d", "sem dados", "#n/a", "#n/d", "nd", "n/d"}
TRUE, FALSE = {"sim", "s", "true", "verdadeiro", "yes", "y"}, {"nao", "não", "n", "false", "falso", "no"}
DATE_FORMATS = [
    (r"^\d{4}-\d{1,2}-\d{1,2}$", "%Y-%m-%d"), (r"^\d{4}/\d{1,2}/\d{1,2}$", "%Y/%m/%d"),
    (r"^\d{1,2}/\d{1,2}/\d{4}$", "DMY/"), (r"^\d{1,2}-\d{1,2}-\d{4}$", "DMY-"), (r"^\d{1,2}\.\d{1,2}\.\d{4}$", "DMY."),
    (r"^\d{1,2}/\d{1,2}/\d{2}$", "DMYs/"),
    (r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?$", "ISO"),
    (r"^\d{1,2}/\d{1,2}/\d{4} \d{1,2}:\d{2}$", "DMYHM"), (r"^\d{1,2}/\d{1,2}/\d{4} \d{1,2}:\d{2}:\d{2}$", "DMYHMS"),
]
PII = {"email": r"^[^@\s]+@[^@\s]+\.[a-zA-Z]{2,}$", "IBAN": r"^[A-Z]{2}\d{2}[ ]?(?:[A-Z0-9]{4}[ ]?){3,7}[A-Z0-9]{0,4}$",
       "telefone": r"^(\+351[ ]?)?[92]\d{2}[ ]?\d{3}[ ]?\d{3}$"}
PII_NAMES = re.compile(r"(^|_)(nif|niss|email|e_mail|telefone|telemovel|iban|morada|cc|passaporte|nome_completo|nome_cliente|data_nascimento)($|_)")
ID_NAMES = re.compile(r"(^|_)(id|cod|codigo|nif|telefone|telemovel|postal|ref|referencia|sku|ean|iban|hs)($|_)")

KEY_NAMES = re.compile(ID_NAMES.pattern + r"|^(n|no|n_o|num|numero|nr)_")  # candidatas a chave única


def blank(s: pd.Series) -> pd.Series:
    """Texto aparado, com os vários «vazios» convertidos em nulo."""
    x = s.astype("string").str.replace("\u00a0", " ").str.strip()
    return x.mask(x.str.lower().isin(NULLS))


# ----------------------------------------------------------------------------- números
def _num_core(x: pd.Series) -> pd.Series:
    x = x.str.replace(r"(€|\$|£|EUR|USD|GBP|%)", "", regex=True).str.replace(r"[\s']", "", regex=True)
    return x.str.replace(r"^\((.*)\)$", r"-\1", regex=True)  # (100) contabilístico = -100


def detect_decimal(s: pd.Series) -> tuple[str, bool]:
    """Devolve (separador decimal, ambíguo?). «1.234» sozinho é ambíguo: 1234 em PT, 1,234 em EN."""
    x = _num_core(blank(s).dropna())
    both = x[x.str.contains(",") & x.str.contains(r"\.")]
    comma = int((both.str.rfind(",") > both.str.rfind(".")).sum()) if len(both) else 0
    dot = len(both) - comma
    only_c = x[x.str.contains(",") & ~x.str.contains(r"\.")]
    only_d = x[x.str.contains(r"\.") & ~x.str.contains(",")]
    comma += int((~only_c.str.fullmatch(r"-?\d{1,3}(,\d{3})+")).sum()) + int(only_d.str.fullmatch(r"-?\d{1,3}(\.\d{3}){2,}").sum())
    dot += int((~only_d.str.fullmatch(r"-?\d{1,3}(\.\d{3})+")).sum()) + int(only_c.str.fullmatch(r"-?\d{1,3}(,\d{3}){2,}").sum())
    if comma == dot == 0:
        amb = bool(len(only_c) or len(only_d))
        return ("," if len(only_d) or not len(only_c) else "."), amb
    return ("," if comma >= dot else "."), bool(comma and dot)


def parse_number(s: pd.Series, decimal: str = "auto") -> pd.Series:
    x = _num_core(blank(s))
    if decimal not in (",", "."):
        decimal, _ = detect_decimal(s)
    thousands = "." if decimal == "," else ","
    # só aceita agrupamentos de milhares bem formados: «1.23» com decimal «,» é erro, não 123
    ok = x.str.fullmatch(rf"[+-]?(\d+|\d{{1,3}}({re.escape(thousands)}\d{{3}})+)?({re.escape(decimal)}\d+)?") & x.str.contains(r"\d")
    sci = x.str.fullmatch(r"[+-]?\d+(\.\d+)?[eE][+-]?\d+").fillna(False)
    y = x.where(ok.fillna(False)).str.replace(thousands, "", regex=False).str.replace(decimal, ".", regex=False)
    return pd.to_numeric(y.where(~sci, x), errors="coerce").astype("Float64")


# ----------------------------------------------------------------------------- datas
def date_formats(s: pd.Series) -> dict[str, int]:
    x = blank(s).dropna()
    out = {}
    for pat, f in DATE_FORMATS:
        n = int(x.str.fullmatch(pat[1:-1]).sum())
        if n:
            out[f] = n
    return out


def detect_dayfirst(s: pd.Series) -> tuple[bool, bool]:
    """(dia primeiro?, ambíguo?) — por omissão, dia primeiro (convenção portuguesa)."""
    m = blank(s).dropna().str.extract(r"^(\d{1,2})[/\-.](\d{1,2})[/\-.]\d{2,4}").dropna().astype(int)
    if m.empty:
        return True, False
    a, b = bool((m[0] > 12).any()), bool((m[1] > 12).any())
    return (not (b and not a)), a == b


def parse_date(s: pd.Series, dayfirst: bool | None = None) -> pd.Series:
    x = blank(s)
    if dayfirst is None:
        dayfirst, _ = detect_dayfirst(s)
    out = pd.Series(pd.NaT, index=s.index, dtype="datetime64[us]")
    for pat, f in DATE_FORMATS:
        m = x.str.fullmatch(pat[1:-1]).fillna(False).astype(bool)
        if not m.any():
            continue
        part = x[m]
        if f == "ISO":
            p = pd.to_datetime(part, errors="coerce", utc=True, format="ISO8601").dt.tz_localize(None)
        elif f.startswith("DMY"):
            sep = {"DMY/": "/", "DMY-": "-", "DMY.": "."}.get(f, "/")
            a, b = ("%d", "%m") if dayfirst else ("%m", "%d")
            fmt = f"{a}{sep}{b}{sep}" + ("%y" if f == "DMYs/" else "%Y") + {"DMYHM": " %H:%M", "DMYHMS": " %H:%M:%S"}.get(f, "")
            p = pd.to_datetime(part, format=fmt, errors="coerce")
        else:
            p = pd.to_datetime(part, format=f, errors="coerce")
        out[m] = p.astype("datetime64[us]")
    return out


def parse_bool(s: pd.Series) -> pd.Series:
    x = blank(s).str.lower()
    out = pd.Series(pd.NA, index=s.index, dtype="boolean")
    out[x.isin(TRUE | {"1"}).fillna(False).astype(bool)] = True
    out[x.isin(FALSE | {"0"}).fillna(False).astype(bool)] = False
    return out


# ----------------------------------------------------------------------------- perfil
def infer(name: str, s: pd.Series) -> dict:
    x = blank(s)
    v = x.dropna()
    v = v.sample(20000, random_state=1) if len(v) > 20000 else v
    r = {"tipo": "texto", "decimal": "", "dia_primeiro": True, "avisos": [], "pessoal": ""}
    if v.empty:
        r["avisos"].append("coluna vazia")
        return r
    for label, pat in PII.items():
        if v.str.fullmatch(pat[1:-1]).mean() > 0.8 and (label != "telefone" or not re.search(r"valor|total|preco|quantidade", name)):
            r["pessoal"] = label
    if not r["pessoal"] and PII_NAMES.search(name):
        r["pessoal"] = "nome da coluna"
    leading0 = v.str.fullmatch(r"0\d+").mean() > 0
    fm = date_formats(v)
    if sum(fm.values()) / len(v) >= 0.85:
        d = parse_date(v).dropna()
        r["tipo"] = "data_hora" if len(d) and (d != d.dt.normalize()).any() else "data"
        r["dia_primeiro"], amb = detect_dayfirst(v)
        if len(fm) > 1:
            r["avisos"].append(f"{len(fm)} formatos de data diferentes")
        if amb and any(k.startswith("DMY") for k in fm):
            r["avisos"].append("ordem dia/mês ambígua: assumido dia primeiro")
        return r
    low = v.str.lower()
    if low.isin(TRUE | FALSE).mean() >= 0.95 and low.nunique() <= 4:
        r["tipo"] = "booleano"
        return r
    if leading0 or r["pessoal"] or ID_NAMES.search(name):
        if leading0:
            r["avisos"].append("zeros à esquerda: mantida como texto")
        return r
    dec, amb = detect_decimal(v)
    n = parse_number(v, dec)
    if n.notna().mean() >= 0.85:
        r["tipo"] = "inteiro" if (n.dropna() % 1 == 0).all() else "decimal"
        r["decimal"] = dec
        if amb:
            r["avisos"].append(f"separador decimal ambíguo: assumido «{dec}»")
    return r


def profile(df: pd.DataFrame) -> pd.DataFrame:
    """Uma linha por coluna: tipo sugerido, nulos, distintos, inválidos, atípicos e avisos."""
    rows = []
    for col in [c for c in df.columns if not str(c).startswith("_")]:
        s = df[col]
        x = blank(s)
        inf = infer(col, s)
        parsed = cast(s, inf)
        invalid = int((parsed.isna() & x.notna()).sum())
        warn = list(inf["avisos"])
        out = 0
        if inf["tipo"] in ("inteiro", "decimal"):
            n = parsed.dropna().astype(float)
            if len(n) >= 20:
                q1, q3 = np.percentile(n, [25, 75])
                if q3 > q1:
                    out = int(((n < q1 - 3 * (q3 - q1)) | (n > q3 + 3 * (q3 - q1))).sum())
        elif inf["tipo"] == "texto" and x.nunique() <= 200:
            low = x.dropna().str.lower()
            if low.nunique() < x.nunique():
                warn.append("mesmos valores com maiúsculas/minúsculas diferentes")
        if invalid:
            warn.append(f"{invalid} valores não convertíveis")
        if out:
            warn.append(f"{out} valores atípicos")
        if inf["pessoal"]:
            warn.append(f"possível dado pessoal ({inf['pessoal']})")
        ex = x.dropna().drop_duplicates().head(3).tolist()
        rows.append({"coluna": col, "tipo": inf["tipo"], "nulos_pct": round(100 * float(x.isna().mean()), 1) if len(x) else 0.0,
                     "distintos": int(x.nunique()), "invalidos": invalid, "atipicos": out, "pessoal": inf["pessoal"],
                     "decimal": inf["decimal"], "dia_primeiro": inf["dia_primeiro"],
                     "exemplos": "(oculto)" if inf["pessoal"] else " · ".join(map(str, ex))[:120], "avisos": "; ".join(warn)})
    return pd.DataFrame(rows)


def score(prof: pd.DataFrame, df: pd.DataFrame) -> dict:
    """Pontuação 0–100: completude (40%), validade (40%), unicidade de linhas (20%)."""
    if prof.empty or df.empty:
        return {"total": 0.0, "completude": 0.0, "validade": 0.0, "unicidade": 0.0, "duplicadas": 0}
    comp = 100 - prof["nulos_pct"].mean()
    val = 100 * (1 - prof["invalidos"].sum() / (len(df) * len(prof)))
    dup = int(df[[c for c in df.columns if not str(c).startswith("_")]].duplicated().sum())
    uni = 100 * (1 - dup / len(df))
    return {"total": round(.4 * comp + .4 * val + .2 * uni, 1), "completude": round(comp, 1), "validade": round(val, 1),
            "unicidade": round(uni, 1), "duplicadas": dup}


def cast(s: pd.Series, spec: dict) -> pd.Series:
    t = spec["tipo"]
    if t in ("inteiro", "decimal"):
        n = parse_number(s, spec.get("decimal") or "auto")
        return n.where((n % 1 == 0).fillna(False)).astype("Int64") if t == "inteiro" else n
    if t in ("data", "data_hora"):
        d = parse_date(s, spec.get("dia_primeiro"))
        return d.dt.normalize() if t == "data" else d
    if t == "booleano":
        return parse_bool(s)
    return blank(s)
