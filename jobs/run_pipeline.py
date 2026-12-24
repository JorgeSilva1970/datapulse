"""Execução agendada (Render Cron Job): python -m jobs.run_pipeline

Atualiza as origens marcadas como agendadas, executa o pipeline e avisa por webhook se houver problemas.
Termina com código 1 em caso de falha, para o Render assinalar a execução.
"""
import logging
import sys

from core import pipeline

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("datapulse.cron")


def main() -> int:
    try:
        r = pipeline.run("agendada")
    except pipeline.Busy as exc:
        log.warning("%s", exc)
        return 0
    for s in r["steps"]:
        log.info("%-9s %-35s %8s linhas  %s", s["status"], s["node"], s["rows"], s["message"])
    log.info("Resultado: %s (%s)", r["status"], r["summary"])
    try:
        pipeline.notify(r)
    except Exception as exc:  # noqa: BLE001
        log.warning("Aviso por webhook falhou: %s", exc)
    return 1 if r["status"] == "falhou" else 0


if __name__ == "__main__":
    sys.exit(main())
