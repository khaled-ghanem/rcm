"""The claim-recovery agent: it reads a denied claim, investigates it with tools over the tenant's knowledge base and
claims data, decides per denied item what to do (appeal on the right route with evidence, close, or ask a clinician or
the admin for what is missing), drafts the package a person approves, and negotiates over several rounds.

Design: docs/claims_and_recovery_architecture.md (section 5). Every factual statement it makes is an assertion backed by
evidence ids that its tools returned; nothing is sent without a person's approval.
"""
