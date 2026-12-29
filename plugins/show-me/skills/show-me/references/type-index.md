# 图型速查（44 型）与语义模式路由

自有蒸馏自 diagram-design v2.6.68 SKILL.md §3（MIT，Cathryn Lavery；见 NOTICE）。
**画之前读对应的 `diagram-design/type-*.md`**；本表只做路由，不替代参考。

## 先选语义模式（行为 / 状态 / 强制 / 风险承载意义时）

先读 `diagram-design/semantic-patterns.md` 选一个主模式，再选最近的视觉型。
模式管语义原语与更紧的预算；型管布局语法。没有匹配的模式就直接选型。

| 行为触发 | 语义模式 → 最近型 |
|---|---|
| 扇入、队列深度、有限容量、瓶颈 | Fan-in queue / bottleneck → data-flow |
| 各阶段重复出现 Question / Input / Governance / Output 槽位 | Stage framework with semantic slots → process |
| 对话 / 松散输入变成结构化持久产物 | Unstructured input → structured artifact → data-flow |
| 两条规则轨迹要比 pass/fail/skipped/not-reached 与首个分叉 | Paired policy-evaluation traces → flowchart |
| 信任边界＋允许/禁止的入口或部署路径 | Secure paved road → architecture |
| 控制按执行位置分组 | Governance / control catalog → layers |
| 防御补偿先前缺口、残余风险传播 | Compensating security layers → layers |
| 层级化、ID 可寻址分解，每块要 I/O、约束、代码链接 | Traceable block decomposition → tree |
| 一个主体经历阶段、等待、重试、取消、终态 | Lifecycle phase map → state |

## 视觉型速查（44）

| 要展示… | 型 | 参考 |
|---|---|---|
| 一个系统快照里的组件＋连接 | 架构 | type-architecture.md |
| 同步的 Before/After 拓扑结构变化＋Changes 台账 | 架构 delta | type-architecture-delta.md |
| 按阶段/部门分的遗留 IT 全景（before 态） | IT 现状 | type-it-state.md |
| 带分支的决策逻辑 | 流程图 | type-flowchart.md |
| 参与者之间按时间排序的消息 | 时序 | type-sequence.md |
| 状态＋转移＋守卫 | 状态机 | type-state.md |
| 实体＋字段＋关系 | ER / 数据模型 | type-er.md |
| 时间轴上的事件 | 时间线 | type-timeline.md |
| 跨职能流程与交接 | 泳道 | type-swimlane.md |
| 双轴定位 / 优先级 | 象限 | type-quadrant.md |
| 多实体在 3–5 个量化维度上打分 | 雷达 | type-radar.md |
| 一个量化序列沿环形类别；角=类别、半径=量 | 极坐标 | type-polar.md |
| 增强回路；末步喂回首步、中心积累状态 | 循环 | type-loop.md |
| 以包含 / 作用域表达层级 | 嵌套 | type-nested.md |
| 父 → 子关系 | 树 | type-tree.md |
| 人/agent/团队的所有权、汇报、路由、升级 | 组织架构图 | type-org-chart.md |
| 堆叠的抽象层 | 层栈 | type-layers.md |
| 一个物体沿一轴拆开的部件： teardown / 开箱 / 装配顺序 | 爆炸轴测 | type-exploded.md |
| 斜俯视的一层平面 / 场地：带家具的房间、按阶段的建筑 | 轴测平面 | type-axonometric-plan.md |
| 集合之间的重叠 | 维恩 | type-venn.md |
| 排名层级或转化漏斗 | 金字塔 / 漏斗 | type-pyramid.md |
| 跨类别的量化比较 | 柱状图 | type-bar.md |
| 起始总量经带符号贡献桥接到终点总量（预算桥、人数增减） | 瀑布 | type-waterfall.md |
| 部分占整体、相对大小就是故事 | 矩形树图 | type-treemap.md |
| 交叉表数据；填充色编码每格的值 | 热力图 | type-heatmap.md |
| 连续趋势、恰好两态间的变化（slopegraph）、每序列一个分布（ridgeline）、多快照排名移动（bump） | 折线 | type-line.md |
| 时间轴上的任务与阶段 | 甘特 | type-gantt.md |
| 两变量相关/分布；bubble（三变量）、beeswarm（一变量逐项点）变体 | 散点 | type-scatter.md |
| 容器集群上的端到端数据栈 | High-Level | type-high-level.md |
| 多参与者顺序流程＋数据交接 | 流程 | type-process.md |
| 多层数据存储＋质量级别与访问策略 | Medallion | type-medallion.md |
| 按角色划分的数据流：每步谁做什么 | 数据流 | type-data-flow.md |
| 数据平台集成拓扑：源 → 核心 → 消费方 | DP 集成 | type-dp-integration.md |
| 按角色/组件的访问权限矩阵 | DP 安全矩阵 | type-dp-security-matrix.md |
| 一个量在各阶段分裂合并，带宽=量 | 桑基 | type-sankey.md |
| 一个观测结果的成因按类别分组（根因分析） | 鱼骨 | type-fishbone.md |
| 价值链 vs 演化：自建/外购/正在移动什么 | Wardley 地图 | type-wardley.md |
| 按状态分的在制品＋WIP 上限与阻塞项 | 看板 | type-kanban.md |
| 一个人在体验各阶段做什么、感受如何 | 用户旅程 | type-journey.md |
| 软件跑在哪： zone / 主机 / 产物 / 副本 / 端口 | 部署 | type-deployment.md |
| 什么依赖什么，含树表达不了的扇入与环 | 依赖图 | type-dependency.md |
| 类＋操作、继承、组合（其余 UML 走别处） | UML 类 | type-uml-class.md |
| 叙事骨干切成 release＋切割线 | 故事地图 | type-story-map.md |
| 物理表：SQL 类型、约束、索引、列级外键 | 数据库 schema | type-db-schema.md |

## 选型经验

- 三列表格能说清同样的事，就用表格。
- 两个型都像有用时，选主导轴；语义模式可以加行为原语，不加第二套布局语法。
- 超复杂度预算（layout-budget.md）就拆「总览＋细节」。
- 导入既有图：先定四个 dial（format / size / detail / audience），见 import-*.md 与 output-spec.md §6。

## vendor 参考的使用注意

`diagram-design/` 是逐字知识 vendor（5 个文件有小改，见 NOTICE），文内提到的 `scripts/self_check.py`、
`scripts/verify-geometry.py`、`assets/template*.html` 指上游插件布局，本 skill 没有这些文件：
验收用本 skill 的 `gates/`，页面照 output-spec.md 与 style-guide.md 直接写，
不复制上游模板。onboarding.md / doctor.md 的插件流程不适用（无插件依赖），皮肤用默认。