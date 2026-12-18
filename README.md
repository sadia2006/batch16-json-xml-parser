# Batch 16 | Python Task 4 | Parsing JSON and XML feeds

Load life sciences logistics feeds into PostgreSQL so operations staff can
review cold-chain temperature excursions and reconcile supplier shipment values.

## Project structure

```text
batch16-json-xml-parser/
|-- .gitignore
|-- README.md
|-- requirements.txt
|-- config/
|   |-- settings.example.ini
|   `-- settings.ini (private)
|-- data/incoming/
|   |-- cold_chain_telemetry.json
|   `-- supplier_asn.xml
|-- logs/ (generated log)
|-- sql/create_semi_structured_tables.sql
`-- src/
    |-- parse_json_telemetry.py
    `-- parse_xml_asn.py
```

## Setup

Use Python 3.12 and the existing PostgreSQL database. In PowerShell from
the project root, install pandas, SQLAlchemy and psycopg2.

```powershell
python -m pip install -r requirements.txt
if (!(Test-Path config/settings.ini)) {
    Copy-Item config/settings.example.ini config/settings.ini
}
```

In the private settings.ini, set host to localhost, port to 5432, dbname
to pharma_task4_db and user to pharma_task4_user. Enter the password without
quotes. Keep credentials out of Git. The account needs schema USAGE and
CREATE, table SELECT, INSERT and TRUNCATE, and sequence USAGE.
Input and SQL paths are relative to the project root. The scripts use
the timestamped log convention below instead of the template's log_file value.

## Run and verify

```powershell
python src/parse_json_telemetry.py
python src/parse_xml_asn.py
Get-Content logs/json_xml_parser_*.log
```

Each script initializes both tables with CREATE TABLE IF NOT EXISTS.
Run either independently. Repeat the commands to check that counts stay stable.

- JSON uses json.load to read shipments. Each reading inherits its carrier
  and route. Temperatures within the configured limits (2 to 8 degrees C,
  inclusive by default) are SAFE. All others are EXCURSION_BREACH.
  Expect four rows in stg_json_cold_chain, two in each category.
- XML uses ElementTree.parse to read the advance shipping notice (ASN).
  Each item inherits the supplier, ASN ID and dispatch date. Each line
  is worth round(shipped_vials * unit_cost_usd, 2) USD.
  Expect three rows in stg_xml_supplier_asn totaling $162,600.00.

Each parser checks its pandas DataFrame before refreshing its table.
TRUNCATE, to_sql with append and the count check share one transaction.
A failed insert rolls back the refresh. Generated IDs and load times may
change across runs.

Both scripts append terminal messages to one file in logs named
json_xml_parser_YYYYMMDD_HHMMSS.log, dated at first run. A failed step
reports its reason and exits with a nonzero status.

Open a SQL session with the following command or use pgAdmin Query Tool.

```powershell
psql -h localhost -p 5432 -U pharma_task4_user -d pharma_task4_db
```

```sql
SELECT shipment_id, carrier_name, origin_hub,
       destination_site, sensor_timestamp,
       temp_celsius, compliance_status
FROM stg_json_cold_chain
ORDER BY record_id;

SELECT compliance_status, COUNT(*) AS total_records
FROM stg_json_cold_chain
GROUP BY compliance_status;

SELECT asn_id, supplier_name, dispatch_date,
       drug_code, batch_no, shipped_vials,
       unit_cost_usd, line_total_usd
FROM stg_xml_supplier_asn
ORDER BY asn_line_id;

SELECT COUNT(*) AS total_records,
       SUM(line_total_usd) AS total_shipment_value
FROM stg_xml_supplier_asn;
```

## GitHub workflow

Develop on `feature/json-xml-parsing` from `main`. Check `git status`
and `git remote -v`. Keep local settings and logs ignored. After approval,
configure origin if absent, push main to an empty repository, then run
`git push -u origin feature/json-xml-parsing` and open a pull request into main.
