# -*- coding: utf-8 -*-
"""一键验证：把每个 notebook 的代码单元格按顺序执行一遍，确认全部可运行。
用法: python3 run_all.py"""
import json, glob, sys

def run_notebook(path):
    nb = json.load(open(path, encoding="utf-8"))
    ns = {}
    cells = [c for c in nb["cells"] if c["cell_type"] == "code"]
    for i, c in enumerate(cells):
        src = "".join(c["source"])
        try:
            exec(compile(src, f"{path}:cell{i}", "exec"), ns)
        except Exception:
            import traceback
            print(f"❌ {path} 单元格 {i} 失败:")
            traceback.print_exc()
            return False
    print(f"✅ {path}: {len(cells)} 个代码单元格全部通过")
    return True

if __name__ == "__main__":
    notebooks = sorted(glob.glob("[0-9][0-9]_*.ipynb"))
    if not notebooks:
        print("没找到 notebook (0*.ipynb)"); sys.exit(1)
    ok = all(run_notebook(p) for p in notebooks)
    print("\n" + ("🎉 全部通过" if ok else "有失败，见上面"))
    sys.exit(0 if ok else 1)
