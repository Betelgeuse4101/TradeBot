ALTER TABLE alerts
    ADD COLUMN target_currency TEXT,
    ADD COLUMN delivery_token UUID,
    ADD COLUMN delivery_lease_until TIMESTAMPTZ,
    ADD COLUMN delivery_currency TEXT,
    ADD COLUMN delivered_at TIMESTAMPTZ;

UPDATE alerts AS a SET target_currency = COALESCE(p.currency, 'RUB')
FROM portfolios AS p
WHERE a.portfolio_id = p.id AND a.condition_type = 'price';

UPDATE alerts AS a SET target_currency = COALESCE(s.currency, 'RUB')
FROM assets AS s
WHERE a.asset_id = s.id AND a.condition_type = 'price';

ALTER TABLE alerts ADD CHECK (condition_type <> 'price' OR target_currency IS NOT NULL);
