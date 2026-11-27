# repo-health-tracker
Repo Health Tracker is a REST service that lets a user register GitHub repositories, take snapshots of their public statistics over time, and query trends and a simple health score. It integrates with the GitHub REST API as its external dependency and stores history in PostgreSQL.

The service contains no LLM or AI component. All behavior is deterministic and explainable.
