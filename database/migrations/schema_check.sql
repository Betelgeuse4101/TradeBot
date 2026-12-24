-- Validate the columns that repositories expect, including legacy schemas
-- adopted with CREATE TABLE IF NOT EXISTS. These statements read no rows.
SELECT id, created_at, updated_at FROM users LIMIT 0;
SELECT id, user_id, name, description, total_value, currency, created_at, updated_at
FROM portfolios LIMIT 0;
SELECT id, portfolio_id, symbol, name, asset_type, quantity, purchase_price,
       current_price, currency, sector, notes, created_at, updated_at
FROM assets LIMIT 0;
SELECT id, user_id, portfolio_id, asset_id, alert_type, condition_type, direction,
       target_value, target_currency, current_value, created_at, delivery_token, delivery_lease_until,
       delivery_currency, delivered_at
FROM alerts LIMIT 0;
SELECT id, symbol, price, currency, updated_at, created_at FROM price_history LIMIT 0;
SELECT id, key, user_id, state, data, updated_at, created_at FROM fsm_states LIMIT 0;
