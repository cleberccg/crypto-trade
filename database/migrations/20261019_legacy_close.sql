-- Explicit DBA migration. Never called by bootstrap or the LIVE worker.
-- MySQL DDL commits implicitly: preserve a consistent backup before applying.
-- Requires the existing live-accounting columns. No data/order deletion.
ALTER TABLE trades
  MODIFY COLUMN quantity DOUBLE NOT NULL,
  MODIFY COLUMN entry_price DOUBLE NOT NULL,
  MODIFY COLUMN stake_amount DOUBLE NOT NULL,
  MODIFY COLUMN exit_price DOUBLE NULL,
  MODIFY COLUMN pnl DOUBLE NULL,
  MODIFY COLUMN pnl_pct DOUBLE NULL,
  MODIFY COLUMN fee DOUBLE NOT NULL DEFAULT 0,
  MODIFY COLUMN total_fees_usdt DOUBLE NULL,
  MODIFY COLUMN gross_pnl DOUBLE NULL,
  MODIFY COLUMN original_quantity DOUBLE NULL,
  MODIFY COLUMN entry_fee_usdt DOUBLE NULL,
  MODIFY COLUMN entry_fee_allocated_usdt DOUBLE NULL,
  MODIFY COLUMN exit_fee_usdt DOUBLE NULL;

ALTER TABLE orders
  MODIFY COLUMN quantity DOUBLE NOT NULL,
  MODIFY COLUMN filled_quantity DOUBLE NOT NULL DEFAULT 0,
  MODIFY COLUMN price DOUBLE NULL,
  MODIFY COLUMN fee DOUBLE NOT NULL DEFAULT 0,
  MODIFY COLUMN fee_usdt DOUBLE NULL,
  MODIFY COLUMN fee_conversion_price DOUBLE NULL,
  MODIFY COLUMN base_fee_quantity DOUBLE NOT NULL DEFAULT 0;


CREATE TABLE IF NOT EXISTS live_legacy_close_events (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	trade_id INTEGER NOT NULL, 
	payload LONGTEXT NOT NULL, 
	recorded_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id)
)ENGINE=InnoDB

;

CREATE TABLE IF NOT EXISTS live_legacy_close_fills (
	symbol VARCHAR(24) NOT NULL, 
	fill_id VARCHAR(64) NOT NULL, 
	trade_id INTEGER NOT NULL, 
	local_order_id INTEGER NOT NULL, 
	payload LONGTEXT NOT NULL, 
	recorded_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (symbol, fill_id)
)ENGINE=InnoDB

;

CREATE TABLE IF NOT EXISTS live_legacy_close_requests (
	trade_id INTEGER NOT NULL AUTO_INCREMENT, 
	request_id VARCHAR(64) NOT NULL, 
	payload LONGTEXT NOT NULL, 
	state LONGTEXT NOT NULL, 
	PRIMARY KEY (trade_id), 
	UNIQUE (request_id)
)ENGINE=InnoDB

;

-- Also upgrade previously staged tables without deleting their evidence.
ALTER TABLE live_legacy_close_requests MODIFY COLUMN payload LONGTEXT NOT NULL, MODIFY COLUMN state LONGTEXT NOT NULL;
ALTER TABLE live_legacy_close_fills MODIFY COLUMN payload LONGTEXT NOT NULL;
ALTER TABLE live_legacy_close_events MODIFY COLUMN payload LONGTEXT NOT NULL;
