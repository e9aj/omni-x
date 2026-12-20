from omnix.store import Store
from omnix.workforce_assignment_evidence import assignment_fingerprint


def test_only_exact_saved_goal_or_shared_assignment_is_comparable(tmp_path):
    store = Store(tmp_path / "assignment.sqlite")
    try:
        ident = store.save_workforce("Fixture", [{"role": "Reviewer", "prompt": "First instruction"}], "Shared scope")
        team = lambda: next(t for t in store.workforce() if t["id"] == ident)
        first = team()
        store.update_workforce(ident, first["name"], [dict(first["tasks"][0], prompt="Second instruction")],
                               first["shared_context"], first["revision"])
        second = team()

        def fingerprint(version, task="Review the same deliverable", kind="goal", altered=False):
            member = version["tasks"][0]
            if kind == "goal":
                prompt = (f"Goal milestone:\n{task}\n\nSaved Workforce context (owner-authored):\nShared scope"
                          f"\n\nSpecialist role: Reviewer\nSaved specialist instructions:\n{member['prompt']}")
            else:
                prompt = f"Shared task context (user supplied):\n{task}\n\nSpecialist assignment:\n{member['prompt']}"
            if altered:
                prompt += " altered"
            policy = {"workforce_id": ident, "workforce_revision": version["revision"], "agent_id": member["agent_id"]}
            return assignment_fingerprint(store.db, {"prompt": prompt, "delegation_role": "Reviewer"}, policy, {})

        for kind in ("goal", "shared"):
            assert fingerprint(first, kind=kind) == fingerprint(second, kind=kind)
            assert fingerprint(first, kind=kind) != fingerprint(second, "Different work", kind)
            assert fingerprint(first, kind=kind, altered=True) is None
        assert fingerprint(first, kind="goal") != fingerprint(first, kind="shared")
        with store.db:
            store.db.execute("UPDATE workforce_versions SET definition_json='{}' WHERE team_id=? AND revision=?",
                             (ident, first["revision"]))
        assert fingerprint(first) is None
    finally:
        store.db.close()
