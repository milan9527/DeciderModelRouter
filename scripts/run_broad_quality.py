"""Production broad suite, real AgentCore turns, and separate paired controls."""

import argparse
import asyncio
import copy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import boto3
import httpx

from app.gateway_effect_judge import grade
from app.gateway_store import clean
from scripts.run_online_quality import Evaluation, now, read, save


class BroadEvaluation(Evaluation):
    async def get(self, url):
        for attempt in range(3):
            try:
                return await super().get(url)
            except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code < 500:
                    raise
                if attempt == 2:
                    raise
                await asyncio.sleep(2 ** attempt)

    async def industry(self, scenario):
        await super().industry(scenario)
        path = self.args.output / "industries" / (scenario["id"] + ".json.gz")
        report = read(path)
        for turn in report["turns"]:
            if turn["status"] == "completed":
                judge = scenario["turn_judges"][turn["number"] - 1]
                turn["grade"] = grade({"judge": judge}, {"complete": True, "text": turn["answer"]})
        save(path, report)

    async def boundary(self):
        """Predeclared route-only check for history-incompatible embedding adapters."""
        for history, expected in [
            ([{"role": "user", "text": "Reply exactly OK."}, {"role": "assistant", "text": "OK"}], "no_route"),
            ([], "selected"),
        ]:
            name = "embedding-with-history" if history else "embedding-without-history"
            path = self.args.output / "boundaries" / (name + ".json.gz")
            if path.exists():
                continue
            body = {k: self.catalog[k] for k in ("catalog_version", "ranking_version", "policy_version")}
            body.update(task={"text": "Generate an English retrieval embedding for: Refunds take three business days.",
                              "output_modality": "embedding"},
                        provider="liquid", execute_target=False, history=history,
                        session={"use_history": False, "stickiness": False},
                        client_request_id=str(uuid4()))
            row = {"request": body, "expected_status": expected, "status": "started", "started_at": now()}
            save(path, row)
            try:
                response = await self.client.post("/api/gateway/runs", json=body)
                response.raise_for_status()
                events = [json.loads(s) for s in response.text.splitlines() if s.strip()]
                rid = next(e["request_id"] for e in events if e.get("request_id"))
                detail = await self.get("/api/gateway/history/" + rid)
                row.update(history=clean(detail), status=detail["status"],
                           passed=detail["status"] == expected)
            except Exception as exc:
                row.update(status="error", error=type(exc).__name__)
            save(path, row)

    async def controls(self):
        specs = self.suite["paired_controls"]
        lookup = {c["id"]: c for c in self.suite["cases"]}
        runners = {}
        for arm in specs["models"]:
            args = SimpleNamespace(**vars(self.args))
            args.output = self.args.output / "controls" / arm
            runner = BroadEvaluation(args, self.client)
            runner.catalog = self.catalog
            runners[arm] = runner
        # Rotate order across pairs. Main default-routing cases run earlier; report this limitation.
        for i, cid in enumerate(specs["case_ids"]):
            arms = list(specs["models"])
            if i % 2:
                arms.reverse()
            for arm in arms:
                row = copy.deepcopy(lookup[cid])
                row["task"]["routing_preferences"]["allowed_models"] = [specs["models"][arm]]
                await runners[arm].one(row)

    async def run(self):
        await super().run()
        await self.boundary()
        await self.controls()
        save(self.args.output / "catalog-end.json.gz", await self.get("/api/gateway/catalog"))
        save(self.args.output / "broad-finished.json", {"finished_at": now(), "suite_version": self.suite["version"]})


async def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--suite", required=True, type=Path)
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--url", default="https://d3eipg2g3l3an3.cloudfront.net")
    args = p.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    hashes = {name: hashlib.sha256(Path(name).read_bytes()).hexdigest() for name in (
        __file__, "scripts/run_online_quality.py", "scripts/broad_business_cases.py",
        "scripts/check_broad_code.py", "app/gateway_effect_judge.py",
    )}
    save(args.output / "source-hashes.json", hashes)
    credentials = json.loads(boto3.client("secretsmanager", region_name="us-east-1").get_secret_value(
        SecretId="DeciderModelRouter/admin-credentials")["SecretString"])
    async with httpx.AsyncClient(base_url=args.url, headers={"X-Decider-Client": "web"},
                                 timeout=httpx.Timeout(240, connect=20), trust_env=False) as client:
        response = await client.post("/api/auth/login", json=credentials)
        response.raise_for_status()
        del credentials
        try:
            await BroadEvaluation(args, client).run()
        finally:
            await client.post("/api/auth/logout", json={})


if __name__ == "__main__":
    asyncio.run(main())
