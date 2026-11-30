"""Create or update the Lyzr agents Paaludar uses, by name, so running it twice creates nothing twice.

  uv run python scripts/lyzr_agents.py          # create missing agents, update the rest
  uv run python scripts/lyzr_agents.py --check  # list what exists, change nothing

Prints the .env lines to add. Agent ids are not secrets; the key stays in .env.
"""

import argparse

from paaludar import buyer_update, intake, lyzr, quality

AGENTS = {"LYZR_INTAKE_AGENT_ID": intake.AGENT, "LYZR_READER_AGENT_ID": intake.READER,
          "LYZR_QUALITY_AGENT_ID": quality.AGENT, "LYZR_UPDATE_AGENT_ID": buyer_update.AGENT}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    c = lyzr.client()
    by_name = {a.get("name"): a.get("_id") or a.get("id") for a in c.agents()}
    for env, spec in AGENTS.items():
        agent_id = by_name.get(spec.name)
        if args.check:
            print(f"{spec.name}: {agent_id or 'missing'}")
            continue
        if agent_id:
            c.update(agent_id, spec)
            print(f"updated {spec.name}")
        else:
            agent_id = c.create(spec)
            print(f"created {spec.name}")
        print(f"{env}={agent_id}")


if __name__ == "__main__":
    main()
