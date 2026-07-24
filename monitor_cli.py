#!/usr/bin/env python3
from __future__ import annotations
import argparse
import logging
import sys
import os

from src.config import load_config, ConfigError
from src.monitor import build_app


def setup_logging(log_path: str) -> None:
    handlers = [logging.StreamHandler(sys.stdout)]
    if log_path and log_path != ":none:":
        os.makedirs(os.path.dirname(os.path.abspath(log_path)), exist_ok=True)
        handlers.append(logging.FileHandler(log_path, encoding="utf-8"))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=handlers,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="汇率监控（日级净涨跌 + Telegram 告警）")
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--dry-run", action="store_true",
                        help="只读模式：真实拉取与计算并打印决策，但不推送、不写库、不写状态")
    args = parser.parse_args()

    try:
        cfg = load_config(args.config)
    except ConfigError as e:
        print(f"配置错误: {e}", file=sys.stderr)
        return 1

    setup_logging(cfg.log_path)
    if cfg.db_path and cfg.db_path != ":memory:":
        os.makedirs(os.path.dirname(os.path.abspath(cfg.db_path)), exist_ok=True)
    app = build_app(cfg)

    logging.info("exchange-rate-monitor start (dry=%s)", args.dry_run)
    try:
        app.run_once(dry_run=args.dry_run)
    finally:
        app.store.close()
        logging.info("exchange-rate-monitor done")
    return 0


if __name__ == "__main__":
    sys.exit(main())