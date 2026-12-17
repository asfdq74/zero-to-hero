// 网站要显示的"内容"，全都集中在这里。
// 想改标题、改文案、加作品？只动这个文件，组件代码一个字都不用碰。
// 这就是"数据与界面分离"：组件只管"怎么显示"，site.js 只管"显示什么"。
//
// 埋了一颗模块 5 的种子：现在这些值写死在文件里；等后端登场，
// 它们可以改成从网络接口实时取——而组件那边照样一个字都不用动。

export const home = {
  heroEyebrow: "PRIVACY-FIRST TEXT WORKBENCH",
  heroTitle: "文字实验室",
  heroSubtitle:
    "先脱敏，再分析。面向中文文本，支持批量任务、历史筛选与个人看板。",
  primaryAction: { label: "开始批量分析", href: "/text-lab" },
  secondaryAction: { label: "打开个人看板", href: "/dashboard" },
  highlights: [
    { value: "脱敏", label: "先处理，再进入队列" },
    { value: "50 条", label: "单个任务批量上限" },
    { value: "30 天", label: "历史默认保留周期" },
  ],
  capabilities: [
    {
      index: "01",
      title: "规则脱敏",
      description:
        "手机号与邮箱先遮罩，身份证、银行卡和疑似令牌也会替换，原文只停留在请求内存。",
      href: "/text-lab",
      action: "进入分析工作台",
    },
    {
      index: "02",
      title: "批量任务",
      description:
        "每行一条或导入 TXT / CSV，入队后由后台 worker 单并发处理并保留进度。",
      href: "/jobs",
      action: "打开任务中心",
    },
    {
      index: "03",
      title: "历史管理",
      description:
        "支持游标分页、情感/日期/关键词筛选、单条删除、清空和自动过期。",
      href: "/history",
      action: "查看历史记录",
    },
    {
      index: "04",
      title: "个人看板",
      description:
        "汇总分析总量、情感分布、时间趋势和代表性脱敏文本，支持按日期范围筛选。",
      href: "/dashboard",
      action: "查看分析看板",
    },
  ],
  workflow: [
    {
      step: "01",
      title: "输入原文",
      detail: "单条粘贴或导入 TXT / CSV，前端先校验批量大小与单条字数。",
    },
    {
      step: "02",
      title: "同步脱敏",
      detail: "请求入口先替换指定敏感字段，任务表只写入脱敏文本。",
    },
    {
      step: "03",
      title: "异步分析",
      detail: "worker 领取任务后输出带声调拼音，同时生成情感分数和标签。",
    },
    {
      step: "04",
      title: "沉淀与看板",
      detail: "结果进入历史与看板，可筛选、删除或导出 CSV / JSON。",
    },
  ],
  privacyBoundary: {
    kicker: "隐私与能力边界",
    title: "原文不入库，分析有边界。",
    copy:
      "当前版本只承诺对规则集明确覆盖的字段做脱敏，不宣称能识别所有敏感信息。",
    items: [
      "原始文本不写入数据库、应用日志或导出文件",
      "历史和导出只包含脱敏文本与命中统计",
      "未命中规则的内容应由使用者判断是否提交",
      "用户反馈仅用于统计展示，不改变历史结果或分析模型",
    ],
  },
  closing: {
    kicker: "下一步",
    title: "从一段脱敏文本开始，走完整个分析闭环。",
    copy: "提交后可在看板查看分布，在任务中心导出 CSV / JSON。",
    href: "/dashboard",
    action: "打开个人看板",
  },
};

export const textLab = {
  heroTitle: "文字实验室",
  heroSubtitle: "先脱敏，再分析。批量中文情绪与拼音工作台",
};
