-- Generic SQL advanced schema: multi-tenant SaaS analytics
-- Approximate row counts:
-- tenants: 2000
-- users: 350000
-- events: 80000000
-- subscriptions: 120000

CREATE TABLE tenants (
  id INTEGER PRIMARY KEY,
  name VARCHAR(160) NOT NULL,
  plan VARCHAR(40) NOT NULL,
  created_at TIMESTAMP
);

CREATE TABLE users (
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  email VARCHAR(255) NOT NULL,
  role VARCHAR(40) NOT NULL,
  created_at TIMESTAMP,
  FOREIGN KEY (tenant_id) REFERENCES tenants(id)
);

CREATE TABLE events (
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  user_id INTEGER,
  event_name VARCHAR(120) NOT NULL,
  properties TEXT,
  created_at TIMESTAMP,
  FOREIGN KEY (tenant_id) REFERENCES tenants(id),
  FOREIGN KEY (user_id) REFERENCES users(id)
);

CREATE TABLE subscriptions (
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  status VARCHAR(40) NOT NULL,
  renewal_date DATE,
  monthly_cents INTEGER NOT NULL,
  FOREIGN KEY (tenant_id) REFERENCES tenants(id)
);

CREATE INDEX idx_users_tenant_id ON users(tenant_id);
CREATE INDEX idx_events_tenant_id ON events(tenant_id);
CREATE INDEX idx_events_created_at ON events(created_at);
CREATE INDEX idx_subscriptions_tenant_id ON subscriptions(tenant_id);
