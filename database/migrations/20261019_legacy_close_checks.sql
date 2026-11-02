-- Read-only checks AFTER the staged migration, with the worker stopped.
-- Use a reviewed read-only session against the explicitly confirmed schema.
-- These results are gates for manual comparison to JSON and Binance evidence.
SET SESSION TRANSACTION READ ONLY;
START TRANSACTION WITH CONSISTENT SNAPSHOT;
SELECT DATABASE() AS schema_name, @@version AS server_version, @@port AS port;
SELECT TABLE_NAME, ENGINE FROM information_schema.TABLES
WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME IN
('trades','orders','live_legacy_close_requests','live_legacy_close_fills','live_legacy_close_events');
SELECT TABLE_NAME, COLUMN_NAME, DATA_TYPE FROM information_schema.COLUMNS
WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME IN
('trades','orders','live_legacy_close_requests','live_legacy_close_fills','live_legacy_close_events')
ORDER BY TABLE_NAME,ORDINAL_POSITION;
SELECT id,symbol,strategy_name,timeframe,status,is_paper,quantity,stake_amount,
entry_fee_usdt,exit_fee_usdt,pnl,exit_price,exit_time,exit_reason
FROM trades WHERE id IN (3080,3081);
SELECT symbol,SUM(quantity) AS tracked_quantity FROM trades
WHERE is_paper=0 AND status IN ('OPEN','DUST') GROUP BY symbol;
SELECT o.* FROM orders o JOIN trades t ON t.id=o.trade_id
WHERE t.is_paper=0 AND UPPER(o.status) NOT IN
('CLOSED','FILLED','CANCELED','CANCELLED','EXPIRED','EXPIRED_IN_MATCH','REJECTED');
SELECT trade_id,request_id,JSON_UNQUOTE(JSON_EXTRACT(state,'$.phase')) AS phase,
JSON_EXTRACT(state,'$.review_required') AS review_required,state
FROM live_legacy_close_requests;
SELECT * FROM orders WHERE trade_id IN (3080,3081) ORDER BY id;
SELECT * FROM live_legacy_close_fills ORDER BY symbol,fill_id;
SELECT COUNT(*) AS audit_events FROM live_legacy_close_events;
COMMIT;
