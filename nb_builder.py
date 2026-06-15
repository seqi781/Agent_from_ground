"""
nb_builder.py — 一个极简的 Jupyter Notebook (.ipynb) 构建工具。

为什么需要它：.ipynb 本质上就是一个 JSON 文件。手写 JSON 很容易格式出错，
所以我们用这个经过测试的小工具，把"一串 markdown / code 单元格"安全地写成
合法的 notebook 文件。教程生成脚本只要专注写内容即可。

用法：
    from nb_builder import Notebook
    nb = Notebook(title="我的教程")
    nb.md("# 标题\n\n一些讲解文字...")
    nb.code("print('hello')")
    nb.save("my_tutorial.ipynb")
"""

import json
import os


class Notebook:
    def __init__(self, title: str = "", kernel: str = "python3"):
        self.cells = []
        self.kernel = kernel
        if title:
            # 标题单元格，作为 notebook 的封面
            self.md(f"# {title}")

    def _lines(self, text: str):
        """nbformat 要求 source 是一个字符串列表，每行(除最后一行)以 \\n 结尾。"""
        if text == "":
            return []
        lines = text.splitlines(keepends=True)
        return lines

    def md(self, text: str):
        """添加一个 Markdown 讲解单元格。"""
        self.cells.append({
            "cell_type": "markdown",
            "metadata": {},
            "source": self._lines(text),
        })
        return self

    def code(self, text: str):
        """添加一个可执行的代码单元格（初始无输出）。"""
        self.cells.append({
            "cell_type": "code",
            "execution_count": None,
            "metadata": {},
            "outputs": [],
            "source": self._lines(text),
        })
        return self

    def to_dict(self):
        return {
            "cells": self.cells,
            "metadata": {
                "kernelspec": {
                    "display_name": "Python 3",
                    "language": "python",
                    "name": self.kernel,
                },
                "language_info": {"name": "python", "version": "3.x"},
            },
            "nbformat": 4,
            "nbformat_minor": 5,
        }

    def save(self, path: str):
        d = os.path.dirname(os.path.abspath(path))
        os.makedirs(d, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, ensure_ascii=False, indent=1)
        print(f"[nb_builder] wrote {path}  ({len(self.cells)} cells)")
        return path


if __name__ == "__main__":
    # 自测：生成一个小 notebook 并校验它能被 json 重新读回
    nb = Notebook(title="nb_builder 自测")
    nb.md("## 这是一个 markdown 单元格\n\n包含**中文**和换行。")
    nb.code("x = 1 + 1\nprint('结果:', x)")
    out = nb.save("/tmp/_nb_builder_selftest.ipynb")
    with open(out, encoding="utf-8") as f:
        reloaded = json.load(f)
    assert reloaded["nbformat"] == 4
    assert len(reloaded["cells"]) == 3
    assert reloaded["cells"][1]["cell_type"] == "markdown"
    assert reloaded["cells"][2]["cell_type"] == "code"
    print("[nb_builder] self-test OK")
