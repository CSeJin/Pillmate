import importlib.util
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / "de" / "scripts" / "eval" / "upload_eval_baseline.py"
spec = importlib.util.spec_from_file_location("upload_eval_baseline", PATH)
upload = importlib.util.module_from_spec(spec)
spec.loader.exec_module(upload)


def test_plan_keys():
    keys = [key for _, key in upload.plan(Path("evaluation/results/x.md"), "eval-v1")]
    assert keys == ["gold/eval/eval-v1/eval-v1.json", "gold/eval/eval-v1/qrels-v1.json",
                    "gold/eval/eval-v1/results/x.md", "gold/eval/eval-v1/results/x.json"]
    assert [key for _, key in upload.plan(Path("evaluation/results/x.md"))][:2] == [
        "gold/eval/eval-v4/eval-v4.json", "gold/eval/eval-v4/qrels-v4.json"]


def test_existing_dataset_is_skipped_but_result_is_refused(tmp_path, monkeypatch, capsys):
    """평가셋·정답이 이미 있으면 건너뛰고 결과만 올린다. 결과가 이미 있으면 멈춘다 (#136)."""
    import sys
    import types
    md = tmp_path / "r.md"
    md.write_text("# 결과\n커밋 `abc1234`\n", encoding="utf-8")
    md.with_suffix(".json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(upload, "plan", lambda m, v: [(md, f"gold/eval/{v}/eval-v4.json"), (md, f"gold/eval/{v}/results/r.md")])
    put, existing = [], {"gold/eval/eval-v4/eval-v4.json"}
    client = types.SimpleNamespace(put_object=lambda **kw: put.append(kw["Key"]))
    monkeypatch.setitem(sys.modules, "utils_s3", types.SimpleNamespace(
        BUCKET="b", get_s3_client=lambda: client, key_exists=lambda k: k in existing))
    assert upload.main([str(md)]) == 0 and put == ["gold/eval/eval-v4/results/r.md"]
    existing.add("gold/eval/eval-v4/results/r.md")
    assert upload.main([str(md)]) == 1 and "이미 있어" in capsys.readouterr().out


def test_dirty_result_is_refused(tmp_path, capsys):
    md = tmp_path / "r.md"
    md.write_text("# 결과\n커밋: abc1234-dirty\n", encoding="utf-8")
    md.with_suffix(".json").write_text("{}", encoding="utf-8")
    assert upload.main([str(md)]) == 1
    assert "-dirty" in capsys.readouterr().out
