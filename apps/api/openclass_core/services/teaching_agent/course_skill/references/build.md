# 制作与打包

## 环境

所有相对路径从本技能目录解析。把当前 SKILL.md 所在目录的绝对路径赋给 S，再设 C="$S/scripts/course.py"，W 指向用户工作区本次的 work/ 子目录。使用 macOS、Linux 或 WSL2。制课需要 Git、Python 3.13+、Node.js 22.19+ 和 npm。先运行 python3 "$C" doctor。缺环境且允许安装依赖时运行 python3 "$C" setup 并再次检查。初装会联网下载固定提交的 [OpenClass Studio](https://github.com/Qianhao-Li/openclass-studio) 和 [agent-package-spec](https://github.com/Qianhao-Li/agent-package-spec)，安装依赖及用于检查课件的 Chromium。Linux 如果缺浏览器系统库，按 Playwright 的提示在有相应权限的环境中准备。

默认使用 XDG_CACHE_HOME（或 ~/.cache）下的 openclass-course/。可将 OPENCLASS_ROOT 设为已完成 npm run studio:setup 的可信公开 Studio 目录。脚本不向模型服务发请求，教学内容由调用本技能的 Agent 编写。脚本不会自动上传文件。若环境受限，继续可做的原件核读、清单、结构化课稿和 status，明确哪些包尚未生成。材料不要放进技能源代码目录。

## 新批次的课表

按 [从资料到课表](planning.md) 运行 discover，核读实际资料，按[出处选择与示例](citations.md)确认学生可见范围，填写 intent.json 的 source_display，执行 arrange。课表、来源映射、任务摘要和课序由工具生成。用户无需填表。教材可在 lessons.title 写课名，tags 提供逐课主题。题库或纯学习目标改用[课程设计](design.md)，填写知识模块和结课任务。arrange 会自动加课号和 #标签。下文给出一个假定首课 ID 为 a01 的课稿例子，换成实际任务 ID 和内容。单独制作多本书时，输出目录的分包/ 下每本有独立总包，公共课程目录列明对应关系。

PDF 按从 1 开始的物理页读取。示例命令为 python3 "$C" pages "$W" s1 3 4 --scale 2，图像和原生文本层在 pages/s1/。工作目录含路径和资料，勿公开。用 status 查看待办。旧版已经有 sources.json 和手工 plan.json 的工作目录，先确认出处选择，在手工 plan.json 顶层加入 source_display，再用 plan 生成 tasks/。

## 课稿结构

每课写 W/lessons/<id>.json。用程序读取任务并拷贝 id、task_sha256，建议 Python 原始字符串配合 json.dumps(...,ensure_ascii=False)，避免手抄哈希及反斜线转义损坏。模型名称可核实时用 model 记录。以下以作者已选择不显示出处为例。全部或部分显示时在对应段或问答中加 [citations](citations.md)。

```python
import json
from pathlib import Path
W = Path("work/course-01")
t = json.loads((W / "tasks/a01.json").read_text())
d = {
    "id": t["id"], "task_sha256": t["task_sha256"],
    "summary":"用两个点看懂单位输入变化引起的输出变化。",
    "sections":[{
        "title":"先算变化量，再算斜率",
        "items":["斜率","例1"],
        "body":r"""直线经过 $(1,3)$ 与 $(3,7)$。横坐标增加 2，纵坐标增加 4。
横坐标每增加 1，纵坐标增加多少？

$$
k=\frac{7-3}{3-1}=2
$$

试着改变横坐标增量，检查纵坐标增量是否始终为它的两倍。

[[visual:rise]]

当横坐标减少 1 时，纵坐标也减少 2。""",
        "lecture":{
            "text":r"""两个点的位置分别是 $(1,3)$ 和 $(3,7)$。沿横轴从 1 到 3 共走了 2 个单位，纵坐标从 3 上升到 7，共增加 4。把纵向的变化平均分给这 2 个横向单位，每个单位对应 $4/2=2$ 的增量。这条直线的斜率就是 2。把滑块移到 1，核对纵向变化是否为 2。""",
            "items":["斜率","例1"]
        },
        "followups":[
           {"basis":"沿横轴从 1 到 3","ask":"要是从右往左读，纵坐标下降了，斜率也会变成负数吗？","answer":"不会。把滑块移到 −1，纵向变化是 −2。两个差同时变号，$(-2)/(-1)=2$。改变读图方向并不改变同一条直线的斜率。"},
           {"basis":"两个差同时变号","ask":"如果横坐标没有变化，能把斜率记为零吗？","answer":"不能。竖直线上的两点横坐标相同，分母为零，比值没有定义。斜率为零的是水平线，纵坐标不变，横坐标有变化。"}
        ]
    }],
    "closing":{"text":"求斜率时，先看横坐标差是否为零，再按相同顺序求两个差。交换两点后斜率应保持不变，可以用这一点检查符号。"},
    "visuals":{"rise":{
        "title":"改变横坐标增量","description":"向左或向右移动，读出纵坐标的变化量。",
        "purpose":"观察两种增量的比例。","engine":"parameter",
        "payload":{"input":{"label":"横坐标增量","min":-3,"max":3,"step":1,"initial":2},
                   "outputs":[{"label":"纵坐标增量","expression":"2*x","digits":0}]}
    }}
}
(W / "lessons" / (t["id"] + ".json")).write_text(json.dumps(d, ensure_ascii=False, indent=2))
```

- 每个 section 对应一个板书位置，先填 lecture.text 和 lecture.items，再按需要填 followups。前者覆盖该段全部条目，后者可省略。每轮追问的 basis 要能在本段主讲或先前解答中找到。所有段落 items 合集与任务一致。结尾直接写 closing.text。不要在主讲或总结附加 ask。参考[先讲后问](teaching.md)。
- 每个 [[visual:名称]] 单独成段，前后空行，只用一次，在 visuals 下提供对应资源。无图可省略 visuals。见 [板书与互动设计](visuals.md)。正文和问答只写 Markdown 和显式公式，避免 HTML、外链图片、图位残留。用 $...$ 或单独成行的 $$ 块。分数明确写 \frac{分子}{分母}，检查 JSON 解码后是否损坏 \frac、\text、\nu 等命令。代码放在代码块里。若校验发现短式丢失或上下标被拆开，核对预览。可将绝对值写成 $\left|v\right|$，把含文字的下标写成明确的符号并另行定义，或把孤立短式放回完整等式。不要为通过检查改动数学含义。
- 在作者工作区保留完整来源定位，学生可见出处统一通过 citations 筛选，不要在正文、图注或问答里另写隐藏内容。不要把个人路径、模型日志、审阅笔记、控制信息和整本原件写进板书。

## 检查和交付

```sh
python3 "$C" check "$W" a01
python3 "$C" status "$W"
python3 "$C" check "$W"
# 对每课执行 review、独立 inventory 和 record，返修后重新送审
python3 "$C" status "$W"
python3 "$C" build "$W" "$PWD/outputs/函数的变化"
```

check 不传 ID 时处理所有课。看 checks/<id>/preview.html、check.json 和 last-run.json。preview.html 从已保存课生成，展示板书、直接可读的主讲和可展开的追问解答，适合在浏览器复核。用实际控件检验桌面上的数值、图文对应与反馈，核读有疑点的图。脚本只检验声明的覆盖、公式转换、资源与回放，不能核实教材是否读全。内容复核结论与按课遗漏清单写在 work/，同时记住重做时同步更新正文、图、提问和答案。

按[逐课独立审阅与返修](review.md)完成每课核读、独立审阅和必要复审，再执行 build。build 核对审批与实际内容并补做必要检查。它通过 OpenClass 的原生服务创建外部编写的空白 C0、完整板书 C 和各轮预制 M。程序按资源自动升级 RIDOC，嵌入图像、交互、离线查看器及依赖。生成分开的单课和总包标识，验证重开、课序、历史、问答定位和资源一致性。相同输入可复用经回读的单课，只有新输出目录才会写入成品。超出原生容量上限按连续课序分卷。每课写简洁的 summary，说明学完能做什么。在 intent.json 中用 overview 写面向学生的全课介绍，再运行 arrange。仅旧版手工流程在 plan.json 中填写。介绍中写明读者、先修要求和学习建议。脚本会写入课程说明与总包概要，不要在该字段记录用户的私密提示。大批量可分组 check，最后整批 build，避免反复生成整套课程。课件分卷与逐课包避免同时导入。

只在确有缺课需交付可用部分时加 --partial。目录列出未纳入的课，无关课继续。原生校验失败看 last-run.json，修复该课后再跑。图的可选增强若持续失败，就地换成可验证的简图、表或文字并同步改动问答，说明退化及缺项。用户指定的核心交互未完成时必须标明。已有线上课程的版本更新应走原仓库版本流程，此新包生成器不改写既有历史。
