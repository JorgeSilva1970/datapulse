"""Histórico de dimensões (SCD tipo 2): guarda uma versão por cada alteração, com período de validade.

history.<tabela> é persistente: ao contrário das restantes camadas, não pode ser refeita a partir de raw. Inclua-a nas cópias de segurança.
Período semiaberto: valido_de <= data < valido_ate. A primeira versão vale desde 1900, para abranger factos anteriores à primeira carga.
"""
from __future__ import annotations

from datetime import date

from . import db, meta

START, END = "DATE '1900-01-01'", "DATE '9999-12-31'"
TECH = ("sk", "valido_de", "valido_ate", "atual", "na_origem")


class HistoryError(ValueError):
    pass


def today() -> date:
    return meta.now().date()


def snapshot(table: str) -> tuple[int, str]:
    """Compara staging com a versão atual e regista as diferenças numa só transação. Repetir sem alterações não muda nada."""
    cfg = meta.histories()[table]
    key, day = cfg["chave"], f"DATE '{today().isoformat()}'"
    s, h, q = db.fq("staging", table), db.fq("history", table), db.q
    with db.tx() as c:
        types = {n: t for n, t in db.columns("staging", table, c) if not n.startswith("_")}
        clash = set(types) & set(TECH)
        if clash:
            raise HistoryError(f"Mude o nome destas colunas na limpeza, porque são reservadas para o histórico: {', '.join(sorted(clash))}.")
        if key not in types:
            raise HistoryError(f"A chave {key!r} já não existe em staging.{table}.")
        n, nd, nn = c.rows(f"SELECT count(*), count(DISTINCT {q(key)}), count({q(key)}) FROM {s}")[0]
        if not n:
            return int(c.one(f"SELECT count(*) FROM {h}") or 0) if db.table_exists("history", table, c) else 0, "origem vazia: histórico mantido"
        if nd != n or nn != n:
            raise HistoryError(f"A chave {key} tem valores repetidos ou vazios: o histórico não foi alterado.")
        cols = list(types)
        listed = ", ".join(map(q, cols))
        if not db.table_exists("history", table, c):
            c.exec(f"CREATE TABLE {h} AS SELECT row_number() OVER (ORDER BY {q(key)}) AS sk, {listed}, {START} AS valido_de, {END} AS valido_ate, "
                   f"TRUE AS atual, TRUE AS na_origem FROM {s}")
            return n, f"{n} versões iniciais"
        old = dict(db.columns("history", table, c))
        diff = [x for x in cols if x in old and old[x] != types[x]]
        if diff:
            raise HistoryError(f"O tipo destas colunas mudou desde o início do histórico: {', '.join(diff)}. Reponha o tipo na limpeza.")
        fresh = [x for x in cols if x not in old]
        for x in fresh:  # coluna nova: completa a versão atual, sem criar versões artificiais
            c.exec(f"ALTER TABLE {h} ADD COLUMN {q(x)} {types[x]}")
            c.exec(f"UPDATE {h} AS h SET {q(x)} = s.{q(x)} FROM {s} AS s WHERE s.{q(key)} = h.{q(key)} AND h.atual")
        track = [x for x in (cfg["colunas"] or cols) if x in types and x != key]
        over = [x for x in cols if x != key and x not in track]
        if over:  # tipo 1: corrige em todas as versões
            c.exec(f"UPDATE {h} AS h SET {', '.join(f'{q(x)} = s.{q(x)}' for x in over)} FROM {s} AS s WHERE s.{q(key)} = h.{q(key)} AND ("
                   + " OR ".join(f"h.{q(x)} IS DISTINCT FROM s.{q(x)}" for x in over) + ")")
        changed = 0
        if track:
            cond = "(" + " OR ".join(f"h.{q(x)} IS DISTINCT FROM s.{q(x)}" for x in track) + ")"
            changed = int(c.one(f"SELECT count(*) FROM {h} AS h JOIN {s} AS s ON s.{q(key)} = h.{q(key)} WHERE h.atual AND {cond}"))
            # segunda alteração no mesmo dia: atualiza a versão desse dia
            c.exec(f"UPDATE {h} AS h SET {', '.join(f'{q(x)} = s.{q(x)}' for x in track)} FROM {s} AS s "
                   f"WHERE s.{q(key)} = h.{q(key)} AND h.atual AND h.valido_de = {day} AND {cond}")
            c.exec(f"UPDATE {h} AS h SET valido_ate = {day}, atual = FALSE FROM {s} AS s WHERE s.{q(key)} = h.{q(key)} AND h.atual AND {cond}")
        top = int(c.one(f"SELECT coalesce(max(sk), 0) FROM {h}"))
        new = int(c.one(f"SELECT count(*) FROM {s} AS s WHERE NOT EXISTS (SELECT 1 FROM {h} AS h WHERE h.{q(key)} = s.{q(key)})"))
        c.exec(f"INSERT INTO {h} (sk, {listed}, valido_de, valido_ate, atual, na_origem) SELECT {top} + row_number() OVER (ORDER BY s.{q(key)}), "
               + ", ".join(f"s.{q(x)}" for x in cols) +
               f", CASE WHEN EXISTS (SELECT 1 FROM {h} AS o WHERE o.{q(key)} = s.{q(key)}) THEN {day} ELSE {START} END, {END}, TRUE, TRUE "
               f"FROM {s} AS s WHERE NOT EXISTS (SELECT 1 FROM {h} AS h WHERE h.{q(key)} = s.{q(key)} AND h.atual)")
        # registos que saíram da origem mantêm-se, assinalados
        c.exec(f"UPDATE {h} AS h SET na_origem = EXISTS (SELECT 1 FROM {s} AS s WHERE s.{q(key)} = h.{q(key)}) WHERE h.atual")
        gone = int(c.one(f"SELECT count(*) FROM {h} WHERE atual AND NOT na_origem"))
        total = int(c.one(f"SELECT count(*) FROM {h}"))
    msg = f"{changed} alterados · {new} novos" + (f" · {gone} ausentes da origem" if gone else "") + (f" · colunas novas: {', '.join(fresh)}" if fresh else "")
    return total, msg
