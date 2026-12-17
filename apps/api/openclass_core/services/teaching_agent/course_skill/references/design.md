# 从一组试题或学习目标设计课程

## 选路与边界

- 有完整教材，用户希望按书学，沿用 [教材规划](planning.md)。即使教材含大量练习也按原目录。给的是若干真题、模拟卷、错题、竞赛题或散题，希望学会解决这类题，选 problems。明确要求逐卷按题号讲时可用原目录 single / separate / custom。以想完成的任务、考试能力、项目或技能为起点，选 goal，资料可有可无。题目和目标并存，按用户希望的组织主线选一种。
- 按用户给定的卷、年份、题号和可用时间设计有限批次。面对明显超出单批能力的开放请求，先报告题量、空白页、估计课数、可用预算及可行切分。按经确认的范围分批，不额外抓题。起点、目标、详略、需精讲全部还是只选典型、能否补题或查证等仅在影响路线且未明确时简短询问。如需选择出处按 [出处规则](citations.md) 确认。纯目标且无外部来源时记录原创，直接推进。
- 所有内部配置由制课 Agent 从自然语言填写。命令从技能目录运行。先用 doctor 检查环境。两条 discover 任选一条，每个新批次用独立目录 W。

~~~sh
python3 scripts/course.py discover "$W" /path/试卷文件夹 --mode problems --brief "已学方程，四套卷按方法讲练，核实所有小问"
python3 scripts/course.py discover "$W" --mode goal --brief "我会解一元一次方程，希望能独立比较两个按量收费的方案"
~~~

## 题库模式

1. discover 提取候选，读原件重查题干、图、页边界、小问、选项与题号。支持编号文本、Markdown、DOCX、PDF 原生文字、JSON 数组或 questions 数组、JSONL、带题干或 question 列的 CSV/TSV。扫描件和手写图片按页目视补录。粘贴的题目先逐字保存在批次专用的输入文件。只选指定试卷目录。脚本按路径记录各卷，不会自动解题。
2. 设定 intent.json 的 roles，默认 main，练习可用 practice，答案和补充资料分别为 answer 和 supplement，后两类不独立出课。用 reviewed 列出已核清题目范围的卷 ID，例如 ["s1","s2"]。在 problems.json 中补全 questions，各项保留 id、source、loc、prompt，PDF 另有 pages。题号重复时按源和位置区分。候选缺项直接补录，误识别的项目用 exclude 留理由。candidates.json 保留提取记录，勿删。queue 仅展示待分析 ID，默认每批 12 题，按难度和上下文调 batch_size 或 --limit。完成一批写回，反复运行到全部有安排。
3. 带答案先独立算，再查答案解析。无答案时完整推导、代回、找反例，记录依据。算法题要核输入、复杂度、边界与小规模对拍。不得执行题面附带的陌生程序。区分题设、所给解答和自拟解法。每种有教学差异的解法写 method、idea（关键线索如何引到方法）、answer、verify。题目保留 parts 的每个小问标签。用 skills 关联一个或多个真正需要训练的模块 ID，常识性先修写在模块的 requires。difficulty 为此批学习者的相对难度 1–5，按推理跨度和关键步骤估计。用 cue、trap 记录识别线索与易错判断。例子中的定位仅演示格式。

~~~json
{"id":"s1q2","source":"s1","loc":"第2题","prompt":"某服务收固定费10元，每次2元。写出n次总价，求3次费用。","parts":["列式","代入"],"skills":["cost"],"tags":["一次函数","固定费用"],"difficulty":1,"cue":"先看零次的成本","trap":"把固定费重复计算","solutions":[{"method":"按固定费和使用费列式","idea":"用量从0增加到n，费用每次增加2","answer":"10+2n，3次16元","verify":"0次10元，3次另加6元"}],"use":"auto"}
~~~

- 另有答案时可加 refs 数组，每项如 {"id":"s2","loc":"第2题解析","pages":[4]}。题干和答案的实际 ref 编号见逐课 tasks 的 sources，写 citations 时按该编号定位。每次对照提供的答案和 AI 推导，冲突未解决用 defer 加 reason。它会限制正式打包。用户已限定范围外的题才用 exclude 加 reason。
- similar 是疑似重复。先核图、条件、小问、目标，完全相同时保留一份主记录，副本只需保留原件字段并写 use=duplicate、duplicate_of 和 reason。相似题的设问或约束有变化要保留为变式。核心原题只安排一次，必要的前置讲解可引用已学方法。作者用 course-map.json 的 question_index 反查每次出现的去向。
- 每个模块先列知识、方法、适用边界和发现思路。按需安排原创基础课以补足题库中的断层。在单模块题中指定典型例题 use=example，或由脚本从 auto 选难度最低的一道。其余 auto 和 practice 组成递进训练。多模块题自动入综合迁移，单模块也可显式 transfer。预留 exam 作末尾独立验收，避开已讲例题的重复版本，优先保留有区分度的新题。如未留验收题，需在 final.exercise 写一项自拟的新任务。
- 每个模块的首课会合并模块 items 与例题 item_ids，整课每项都要由板书和主讲实际覆盖。练习题先分析题意与朴素尝试，再逐步推导、检验与反思。主讲后安排有针对性的学生追问和回答。每道题教会学生依据什么选择方法，如何排除错误路线。试题年份、卷名、编号只按出处选择展示。

## 目标模式

从用户要完成的真实任务倒推。先写结课任务、通过标准与迁移条件，再列需要的子能力，保留学习者已掌握的前提，拆出缺失基础。每个模块讲解一种可检验的能力，示范、带练、独立应用可同课或按需拆开。最后一课换新数据或新情境，给出可独立尝试的任务、检查标准、完整解决过程和改错方法。预设追问仍紧跟主讲。按结果建议回看哪一个前置模块。

无材料时，使用可独立推导、演示或复算的内容。exercise 是自拟的完整任务题面，不含答案。原创建模假设应明确。不能将目标或 AI 自拟材料冒充教材。涉及需要核实的事实时使用有权限的可靠原件，记录版本及定位；资料不足时说明限制。已提供的零散材料直接分配给需要它的课，使用 refs 数组标注。没有用到某份资料时写 unused_reason。纯目标发现阶段不会生成伪文件，出处默认 none。后续引入真实资料时按有资料流程重新登记并确认出处。

## 两种模式共用的课表

将下例字段并入 intent.json，保留真实 brief 与作者选择。design.learner、target、模块标题、goal 和 check 面向学生，不能含个人信息、答案或隐藏出处。modules 可乱序输入。requires 是直接先修模块 ID，level 为 1–5。先满足全部先修关系，再按相对难度、基础课优先、题目覆盖的不同来源数从多到少、作者原序排同级。所有模块必须能通向 final.requires，最终按先修顺序正向教。每一课给准确的 tags。新模式不混用旧课表顶层的 lessons 和 scope。

~~~json
{
  "mode":"goal","title":"用费用模型做选择","source_display":{"mode":"none"},
  "design":{
    "learner":"会解一元一次方程","target":"根据两份报价给出有依据的选择建议",
    "modules":[
      {"id":"compare","requires":["cost"],"level":2,"title":"两种方案的交点","goal":"算出同价用量","check":"代回两式并验证交点两侧","tags":["一次函数","交点"],"items":["相等条件","两侧代入"],"exercise":"费用为 10+2n 和 4n，n 是非负整数，何时相同？"},
      {"id":"cost","title":"固定费与使用费","goal":"把文字报价写成式子","check":"检验零用量和单位增量","tags":["一次函数","建模"],"items":["固定项","单位价格"],"exercise":"固定费5元，每次3元，求n次总价。"}
    ],
    "final":{"title":"独立比较新报价","requires":["compare"],"goal":"给出分段建议","check":"列出适用范围、边界和验证算例","items":["比较与决策"],"tags":["一次函数","方案选择"],"exercise":"A 收12元另加每次2元，B 每次5元。使用次数为非负整数，怎样选择？"}
  }
}
~~~

- 题库模式改为 problems。每题 skills 引用上述模块 ID，模块可设 kind=foundation 或 method。模块若已有原题作为例题则可省略 exercise。practice_size 默认 3，控制每节容纳的原题数，按题目长短调整。可在模块加 practice_title，在 final 加 transfer_title。final 为末尾综合应用模块，先跨题迁移，再做结课任务。新课例或验收所用的原创题都要先出题后独立验证。
- 目标模式一个模块默认一课。需要多节时将模块的 items、exercise、refs 拆到 steps 数组中，各步填写 title、items、exercise、具体 tags，按需覆盖 goal、check；kind 依次选 foundation、method、practice、transfer 中所需的项。每个模块的最后一步是后续模块的先修。final 仍需独立的实际任务和标准。
- 用 max_lessons 表达确有的课数预算。超出时先调整分组和结构，禁止默默漏题。公开标签自动以 # 附在每节标题末尾并写入 RIDOC tags，见 SKILL.md。题目标签与模块标签合并，避免把无关知识点带给全模块。
- 顺序由 arrange 编译，检查 course-map.json，执行 check、review、inventory、record、build，详见 [审阅](review.md) 和 [打包](build.md)。按编号生成逐课/模块/单课.ridoc、预览/模块/单课.html、学习路线.html 和总包，内外课序一致。进度版保留原编号并标明缺项，缺先修的后续课不提前交付。不要把工作目录或内部解题记录交给学生。
