##############################################################################
# Script Name   : parse_xml_asn.py
# Objective     : Calculate and load supplier shipment values
# Created By    : Sadia
# Created Date  : 18-12-2026
# Modified By   : Sadia
# Modified Date : 18-12-2026
# Comments      : Batch 16 - Python Task 4
##############################################################################
# Pseudocode
# 1. Start logging and read settings.
# 2. Connect and initialize staging tables.
# 3. Flatten and validate the XML feed.
# 4. Refresh the target table atomically and report the count.

# 1. Imports
import configparser
import logging
import xml.etree.ElementTree as ET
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
            "SELECT has_table_privilege('stg_xml_supplier_asn', 'TRUNCATE') "
            "AND has_table_privilege('stg_xml_supplier_asn', 'INSERT') "
            "AND has_table_privilege('stg_xml_supplier_asn', 'SELECT')"
        ).scalar_one()
        if not allowed:
            raise PermissionError("Staging table requires TRUNCATE, INSERT and SELECT")


# 4. Data Parsing and Transformation
def parse_feed(config):
    path = ROOT / config["paths"]["xml_input_file"]
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as error:
        raise ValueError(f"Invalid XML: {error}") from error

    header = root.find("ShipmentHeader")
    if header is None or not header.get("dispatch_date"):
        raise ValueError("Missing ShipmentHeader or dispatch_date")
    dispatch_date = datetime.strptime(header.get("dispatch_date"), "%Y-%m-%d").date()

    records = []
    for item in root.findall("./Items/Item"):
        shipped_vials = int(item.findtext("shipped_vials"))
        unit_cost_usd = float(item.findtext("unit_cost_usd"))
        line_total_usd = round(shipped_vials * unit_cost_usd, 2)
        if not isfinite(line_total_usd):
            raise ValueError("Invalid line total")
        records.append({
            "asn_id": root.get("asn_id"),
            "supplier_name": root.get("supplier"),
            "dispatch_date": dispatch_date,
            "drug_code": item.findtext("drug_code"),
            "batch_no": item.findtext("batch_no"),
            "shipped_vials": shipped_vials,
            "unit_cost_usd": unit_cost_usd,
            "line_total_usd": line_total_usd,
        })

    frame = pd.DataFrame(records)
    if frame.empty or frame.replace(r"^\s*$", None, regex=True).isna().any().any():
        raise ValueError("Empty feed or missing required values")
    return frame


# 5. Database Loading
def load_records(engine, frame):
    with engine.begin() as conn:
        conn.exec_driver_sql("TRUNCATE TABLE ONLY stg_xml_supplier_asn")
        frame.to_sql("stg_xml_supplier_asn", conn, if_exists="append", index=False)
        count = conn.exec_driver_sql("SELECT COUNT(*) FROM stg_xml_supplier_asn").scalar_one()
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
        logging.info(f"{step}: Parsing and flattening XML data")
        frame = parse_feed(config)
        logging.info(f"{step} completed: {len(frame)} records parsed and validated")

        step = "step_5"
        logging.info(f"{step}: Calculating total shipment valuation")
        valuation = frame["line_total_usd"].sum()
        logging.info(f"{step} completed: Total shipment valuation: ${valuation:,.2f}")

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
