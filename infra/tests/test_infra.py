import os, sys, importlib.util, pulumi
MODE = os.environ.get("MODE", "aws")
CAPTURE = []
class Mocks(pulumi.runtime.Mocks):
    def new_resource(self, args):
        outs = dict(args.inputs); t = args.typ
        if t == "aws:s3/bucket:Bucket": outs.update(bucket="ner-prostata-abc", arn="arn:aws:s3:::ner-prostata-abc")
        if t == "aws:ecr/repository:Repository": outs.update(repository_url=f"000000000000.dkr.ecr.us-east-1.amazonaws.com/{args.inputs.get('name')}", registry_id="000000000000")
        if t == "aws:iam/role:Role": outs.update(arn=f"arn:aws:iam::000000000000:role/{args.inputs.get('name')}")
        if t.endswith("ExpressGatewayService"): outs.update(ingress_paths=[{"accessType":"PUBLIC","endpoint":f"{args.inputs.get('serviceName')}.ecs.us-east-1.on.aws"}], service_arn="arn:svc")
        if t == "docker-build:index:Image": outs.update(ref="repo@sha256:123")
        CAPTURE.append((t, args.name, args.provider))
        return [args.name + "_id", outs]
    def call(self, args):
        return {"userName": "AWS", "password": "pw", "authorizationToken": "x", "proxyEndpoint": "x", "expiresAt": "x", "id": "x"}
pulumi.runtime.set_mocks(Mocks(), project="ner-prostata-infra", stack=MODE, preview=False)
CONFIG = {"ner-prostata-infra:apiKey": "k", "ner-prostata-infra:emulator": "true" if MODE == "local" else "false"}
if MODE == "aws":
    CONFIG["ner-prostata-infra:apiImage"] = "000000000000.dkr.ecr.us-east-1.amazonaws.com/ner-prostata-api@sha256:abc"
    CONFIG["ner-prostata-infra:uiImage"] = "000000000000.dkr.ecr.us-east-1.amazonaws.com/ner-prostata-ui@sha256:def"
pulumi.runtime.set_all_config(CONFIG)
spec = importlib.util.spec_from_file_location("prog", str(__import__("pathlib").Path(__file__).resolve().parents[1] / "__main__.py")); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)

@pulumi.runtime.test
def test_services():
    def check(args):
        api_pc, ui_pc = args
        envs = {e["name"]: e["value"] for e in ui_pc["environments"]}
        print("\nAPI image:", api_pc["image"]); print("UI env:", envs)
        assert envs["API_URL"] == "https://ner-prostata-api.ecs.us-east-1.on.aws"
        types = sorted({t for t, _, _ in CAPTURE}); print(MODE, len(CAPTURE), types)
        if MODE == "local":
            assert all(p for t, n, p in CAPTURE if t.startswith("aws:") and t != "pulumi:providers:aws"), "falta provider"
            assert api_pc["image"].startswith("public.ecr.aws/")
        else:
            assert "@sha256:" in api_pc["image"]
    return pulumi.Output.all(m.api_service.primary_container, m.ui_service.primary_container).apply(check)
