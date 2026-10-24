-- ---------------------------------------------------------------------------
-- Local / Docker demo schema for SmartBill.
--
-- The production DDL is not part of this repository, so these tables are
-- reconstructed from the columns the application reads and writes. They are
-- used ONLY for the Docker demo and the automated tests; the application's
-- queries are unchanged. To use your exact production schema instead, replace
-- this file with the output of:
--     pg_dump --schema-only -t paymenttransactions -t paymentcompanydetails \
--             -t branchdetails -t users smartbill_db > docker/init.sql
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS branchdetails (
    branchcode       VARCHAR(20) PRIMARY KEY,
    branchname       VARCHAR(200),
    region           VARCHAR(100),
    province         VARCHAR(100),
    commission_rate  NUMERIC,
    fed_rates        NUMERIC
);

CREATE TABLE IF NOT EXISTS paymentcompanydetails (
    id                       SERIAL PRIMARY KEY,
    co_code                  VARCHAR(50),
    company_name             VARCHAR(255),
    address_line_1           VARCHAR(255),
    address_line_2           VARCHAR(255),
    branch_code              VARCHAR(20),
    debit_ac_no              VARCHAR(50),
    credit_ac_no             VARCHAR(50),
    pkr_ac_no                VARCHAR(50),
    products                 VARCHAR(100),
    fixed_or_not_fixed       VARCHAR(20),
    rate_type                VARCHAR(50),
    charges_per_transaction  NUMERIC,
    charges_percentage       NUMERIC,
    condition_1_operator     VARCHAR(5),
    condition_1_amount       NUMERIC,
    condition_1_charge       NUMERIC,
    condition_2_operator     VARCHAR(5),
    condition_2_amount       NUMERIC,
    condition_2_charge       NUMERIC
);
CREATE INDEX IF NOT EXISTS ix_pcd_code_product ON paymentcompanydetails (co_code, products);

CREATE TABLE IF NOT EXISTS paymenttransactions (
    id                SERIAL PRIMARY KEY,
    company_code      VARCHAR(50),
    company_name      VARCHAR(255),
    payment_mode      VARCHAR(50),
    product_code      VARCHAR(50),
    product_name      VARCHAR(255),
    amount            NUMERIC(18, 2),
    status            VARCHAR(50),
    transaction_date  TIMESTAMP,
    debit_account     VARCHAR(50),
    referemce_number  VARCHAR(100),
    publish_date      TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_pt_company_mode ON paymenttransactions (company_code, payment_mode);

CREATE TABLE IF NOT EXISTS users (
    id        SERIAL PRIMARY KEY,
    username  VARCHAR(150) UNIQUE NOT NULL,
    password  VARCHAR(255) NOT NULL
);
