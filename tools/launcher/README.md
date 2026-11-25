# tools/launcher —— 图形化一键启动（仓库版）

一个窗口里把仓库自带的脚本串起来：环境自检、JTAG 下载、读串口、做 SD 卡、编码图片、
渲染结果图、对标注评分。**代码里没有任何本机绝对路径**，换机器只要装好 Python 就能跑。

## 用法

| 方式 | 命令 |
| --- | --- |
| 双击 | `tools\launcher\launcher.bat` |
| 命令行开窗 | `python tools\launcher\launcher_gui.py` |
| 列出动作 | `python tools\launcher\launcher_gui.py --list` |
| 不开窗跑一个动作 | `python tools\launcher\launcher_gui.py --run selfcheck` |
| 带参数 | `python tools\launcher\launcher_gui.py --run render --arg "board\logs\serial_xxx.txt data\images_philips_a3c"` |

## 动作从哪来

全部写在同目录 `actions.json`，一项一条命令行。占位符：

- `{repo}` 仓库根目录（由脚本位置自动推出）
- `{py}` 当前 Python 解释器
- `{pythonw}` 同目录的 pythonw.exe（没有则退回 python.exe）
- `{pysh}` powershell
- `{arg}` 界面里「参数」输入框的内容（按空格切分，支持引号）

加一个动作 = 在 `actions.json` 里加一个对象，不用改 Python。

## 依赖

- Python 3.8+（渲染结果图需要 `numpy` 和 `pillow`；只跑 PowerShell 动作可以不装）
- Xilinx SDK 2018.3（仅 JTAG 下载需要；找不到会提示改用 SD 卡启动）
- Windows PowerShell 5.1（系统自带）

`python -m pip install numpy pillow` 即可满足渲染/编码需求。

## 自检顺序（换电脑后）

1. `--run selfcheck`：看 python / numpy / PIL / 串口 / SDK / 位流是否齐全；
2. 没有板子也能做的：`--run render --arg "board\logs\<日志> data\images_philips_a3c"`
   （仓库 `board\logs` 里自带实机日志，`data\images_philips_a3c` 自带 50 张图）；
3. 有板子：`--run jtag`（JTAG 烧写）或 `--run serial`（SD 卡启动时只看串口）。
