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
        "gold/eval/eval-v2/eval-v2.json", "gold/eval/eval-v2/qrels-v2.json"]


def test_dirty_result_is_refused(tmp_path, capsys):
    md = tmp_path / "r.md"
    md.write_text("# 결과\n커밋: abc1234-dirty\n", encoding="utf-8")
    md.with_suffix(".json").write_text("{}", encoding="utf-8")
    assert upload.main([str(md)]) == 1
    assert "-dirty" in capsys.readouterr().out
