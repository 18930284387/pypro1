BEGIN;

INSERT INTO roles (name)
VALUES ('admin'), ('staff'), ('instructor'), ('auditor')
ON CONFLICT (name) DO NOTHING;

INSERT INTO users (username, password_hash)
VALUES
  ('admin', 'CHANGE_ME_HASHED_PASSWORD'),
  ('staff01', 'CHANGE_ME_HASHED_PASSWORD')
ON CONFLICT (username) DO NOTHING;

INSERT INTO sites (name, code)
VALUES
  ('Central Campus', 'CENTRAL'),
  ('West Branch', 'WEST')
ON CONFLICT (code) DO NOTHING;

INSERT INTO trainees (site_id, full_name, phone, status)
SELECT s.id, 'Alex Turner', '555-0101', 'active'
FROM sites s
WHERE s.code = 'CENTRAL'
AND NOT EXISTS (
    SELECT 1 FROM trainees t WHERE t.full_name = 'Alex Turner'
);

COMMIT;
