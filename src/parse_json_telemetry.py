##############################################################################
# Script Name   : parse_json_telemetry.py
# Objective     : Classify and load cold-chain readings
# Created By    : Sadia
# Created Date  : 18-12-2026
# Modified By   : Sadia
# Modified Date : 18-12-2026
# Comments      : Batch 16 - Python Task 4
##############################################################################
# Pseudocode
# 1. Start logging and read settings.
# 2. Connect and initialize staging tables.
# 3. Flatten and validate the JSON feed.
# 4. Refresh the target table atomically and report the count.

# 1. Imports
import configparser
import json
import logging
from datetime import datetime
from math import isfinite
from pathlib import Path

import pandas as pd
from sqlalchemy import URL, create_engine


# 2. Configuration and Logging
ROOT = Path(__file__).resolve().parents[1]
SCRIPT = Path(__file__).name


def setup_logging():
    folder = ROOT / "logs"
    folder.mkdir(exist_ok=True)
    files = sorted(folder.glob("json_xml_parser_????????_??????.log"))
    path = files[0] if files else folder / f"json_xml_parser_{datetime.now():%Y%m%d_%H%M%S}.log"
    logging.basicConfig(
        level=logging.INFO, format="%(message)s",
        handlers=[logging.StreamHandler(), logging.FileHandler(path, encoding="utf-8")],
    )


def read_config():
    config = configparser.ConfigParser(interpolation=None)
    with (ROOT / "config/settings.ini").open(encoding="utf-8-sig") as source:
        config.read_file(source)
    return config


# 3. Database Connection and Schema Initialization
def connect_database(db):
    url = URL.create(
        "postgresql+psycopg2", username=db["user"], password=db["password"],
        host=db["host"], port=int(db["port"]), database=db["dbname"],
    )
    engine = create_engine(url, hide_parameters=True)
    with engine.connect() as conn:
        allowed = conn.exec_driver_sql(
            "SELECT has_schema_privilege(current_schema(), 'USAGE') "
            "AND has_schema_privilege(current_schema(), 'CREATE')"
        ).scalar_one()
        if not allowed:
            raise PermissionError("Schema requires USAGE and CREATE")
    return engine


def initialize_schema(engine, path):
    with engine.begin() as conn:
        conn.exec_driver_sql(path.read_text(encoding="utf-8"))
        allowed = conn.exec_driver_sql(
            "SELECT has_table_privilege('stg_json_cold_chain', 'TRUNCATE') "
            "AND has_table_privilege('stg_json_cold_chain', 'INSERT') "
            "AND has_table_privilege('stg_json_cold_chain', 'SELECT')"
        ).scalar_one()
        if not allowed:
            raise PermissionError("Staging table requires TRUNCATE, INSERT and SELECT")


# 4. Data Parsing and Transformation
def parse_feed(config):
    path = ROOT / config["paths"]["json_input_file"]
    with path.open(encoding="utf-8") as source:
        try:
            shipments = json.load(source)
        except json.JSONDecodeError as error:
            raise ValueError(f"Invalid JSON: {error}") from error

    minimum = config.getfloat("compliance", "min_safe_temp_c")
    maximum = config.getfloat("compliance", "max_safe_temp_c")
    if not (isfinite(minimum) and isfinite(maximum) and minimum <= maximum):
        raise ValueError("Invalid temperature limits")

    records = []
    for shipment in shipments:
        carrier = shipment.get("carrier") or {}
        route = shipment.get("route") or {}
        readings = shipment.get("readings")
        if not isinstance(readings, list) or not readings:
            raise ValueError("Missing or empty readings list")
        for reading in readings:
            temp = float(reading["temp_celsius"])
            if not isfinite(temp):
                raise ValueError("Invalid temperature")
            records.append({
                "shipment_id": shipment.get("shipment_id"),
                "carrier_name": carrier.get("name"),
                "origin_hub": route.get("origin_hub"),
                "destination_site": route.get("destination_site"),
                "sensor_timestamp": datetime.strptime(reading["timestamp"], "%Y-%m-%d %H:%M:%S"),
                "temp_celsius": temp,
                "compliance_status": "SAFE" if minimum <= temp <= maximum else "EXCURSION_BREACH",
            })

    frame = pd.DataFrame(records)
    if frame.empty or frame.replace(r"^\s*$", None, regex=True).isna().any().any():
        raise ValueError("Empty feed or missing required values")
    return frame


# 5. Database Loading
def load_records(engine, frame):
    with engine.begin() as conn:
        conn.exec_driver_sql("TRUNCATE TABLE ONLY stg_json_cold_chain")
        frame.to_sql("stg_json_cold_chain", conn, if_exists="append", index=False)
        count = conn.exec_driver_sql("SELECT COUNT(*) FROM stg_json_cold_chain").scalar_one()
        if count != len(frame):
            raise ValueError("Inserted count does not match input")
    return count


# 6. Main Execution
def main():
    setup_logging()
    logging.info(f"{SCRIPT} started at {datetime.now():%d/%m/%Y %H:%M:%S}")
    step = "step_1"
    try:
        logging.info(f"{step}: Reading configuration")
        config = read_config()
        logging.info(f"{step} completed: Configuration read")

        step = "step_2"
        logging.info(f"{step}: Establishing database connection")
        engine = connect_database(config["database"])
        logging.info(f"{step} completed: Database connection established")

        step = "step_3"
        logging.info(f"{step}: Initializing database tables")
        initialize_schema(engine, ROOT / config["paths"]["sql_init_file"])
        logging.info(f"{step} completed: Database tables initialized")

        step = "step_4"
        logging.info(f"{step}: Parsing and flattening JSON data")
        frame = parse_feed(config)
        logging.info(f"{step} completed: {len(frame)} records parsed and validated")

        step = "step_5"
        logging.info(f"{step}: Counting temperature excursions")
        excursions = (frame["compliance_status"] == "EXCURSION_BREACH").sum()
        logging.info(f"{step} completed: Excursions detected: {excursions}")

        step = "step_6"
        logging.info(f"{step}: Loading records into PostgreSQL")
        count = load_records(engine, frame)
        logging.info(f"{step} completed: Records loaded: {count}")
    except Exception as error:
        reason = " ".join(str(getattr(error, "orig", error)).split())
        logging.error(f"{step} failed: {reason or type(error).__name__}")
        return 1

    logging.info(f"{SCRIPT} completed at {datetime.now():%d/%m/%Y %H:%M:%S}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
