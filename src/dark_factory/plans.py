"""Read-only access to historical plan versions and decisions."""

from .domain import FactoryError


class PlanHistory:
    def __init__(self, store):
        self.store = store

    def with_events(self, plan_id):
        plan = self.store.get("plans", plan_id)
        if not plan:
            raise FactoryError("plan_not_found", "Unknown plan")
        plan["events"] = self.store.run_events(plan_id)
        return plan

    def list(self, issue_id=None):
        if issue_id is not None:
            return self.store.find("plans", "issue_id", [issue_id])
        return self.store.all("plans")
