"""The claims world: one schema for contracts, regulations, members, approvals, claims, decisions and documents.

Two fillers write it. `synthetic` builds a coherent simulated world (real payer names and real prices, services and
diagnoses from the hospital export; generated contracts, documents and payer decisions) into a sandbox tenant, with an
answer key for every denial. Real tenants fill the same tables through the admin uploads (`kb`). The recovery agent and
its tools read only the tables of their own tenant, so a real tenant never sees a synthetic contract.
"""
