export const SAMPLE_PROMPTS = [
  "我准备元旦和三个朋友去杭州玩三天，预算每人1500元，希望体验当地特色美食，不想去太商业化的网红景点，希望路线合理，不要每天走太多路。",
  "下个月和父母去北京玩4天，人均预算3000元，想看故宫和长城，节奏轻松一点，不吃辣。",
  "周末和对象去成都玩2天，主要想吃本地小吃、看大熊猫，预算每人1200元，可以打车。",
  "国庆带6岁孩子去上海玩4天，预算总共1万元，想去迪士尼和博物馆，不要太赶。",
];

export const INTERESTS = ["美食", "历史人文", "自然风光", "博物馆", "摄影", "亲子", "夜游", "购物", "艺术", "本地体验", "休闲", "建筑", "主题乐园", "宗教"];
export const AVOID_OPTIONS = ["商业化", "网红", "拥挤", "爬山", "购物", "博物馆", "长距离步行", "早起", "辣"];
export const TRANSPORT_OPTIONS = [
  { value: "public_transit", label: "公交/地铁" },
  { value: "walking", label: "步行" },
  { value: "mixed", label: "智能混搭" },
  { value: "rideshare", label: "打车" },
  { value: "driving", label: "自驾" },
  { value: "bicycle", label: "骑行" },
];
export const PACE_OPTIONS = [
  { value: "relaxed", label: "轻松 · 少走路" },
  { value: "moderate", label: "适中 · 均衡" },
  { value: "intense", label: "紧凑 · 多打卡" },
];

export const EXAMPLE_PROMPTS = [
  "我准备元旦和三个朋友去杭州玩三天，预算每人1500元，希望体验当地特色美食，不想去太商业化的网红景点，希望路线合理，不要每天走太多路。",
  "下个月和父母去北京玩4天，人均预算3000元，想看故宫和长城，节奏轻松一点。",
  "周末和对象去成都玩2天，主要想吃本地小吃、看大熊猫，预算每人1200元，可以打车。",
  "国庆带6岁孩子去上海玩4天，预算总共10000元，想去迪士尼和博物馆，不要太赶。",
];

export const IMAGE_STYLES = ["写实旅行摄影", "水彩手绘插画", "国潮海报", "极简扁平设计", "电影感光影", "旅行手账拼贴"];
export const IMAGE_RATIOS = ["1:1", "4:3", "3:4", "16:9", "9:16"];
export const IMAGE_TEMPLATES = [
  { label: "旅行宣传海报", prompt: "一张旅游目的地宣传海报，主体是城市地标与山水风景，构图大气，留白用于放置标题，色彩明快有高级感", style: "国潮海报", ratio: "3:4" },
  { label: "旅行封面", prompt: "旅行攻略封面图，清晨柔和光线下的城市与街巷，有旅行者在路上，画面干净、有故事感", style: "写实旅行摄影", ratio: "16:9" },
  { label: "景点介绍配图", prompt: "景点风景介绍配图，突出自然与人文细节，明亮自然光，画面真实不夸张", style: "写实旅行摄影", ratio: "4:3" },
  { label: "旅行纪念图", prompt: "温馨的旅行纪念插画，包含地标、当地美食与行李元素，手账风格，构图丰富", style: "旅行手账拼贴", ratio: "1:1" },
];

export const MODEL_PRESETS = [
  { key: "deepseek", name: "DeepSeek", provider: "deepseek", base_url: "https://api.deepseek.com/v1", model_hint: "例如 deepseek-chat（以官方文档为准）", types: ["chat"], functions: ["requirement_parsing", "summarization", "guide_generation", "assistant", "deep_reasoning"] },
  { key: "volcengine", name: "火山引擎方舟", provider: "volcengine", base_url: "https://ark.cn-beijing.volces.com/api/v3", model_hint: "填写推理接入点 ID 或模型 ID（以方舟控制台为准）", types: ["chat", "reasoning", "multimodal", "image"], functions: ["requirement_parsing", "deep_reasoning", "guide_generation", "summarization", "assistant"] },
  { key: "dashscope", name: "阿里云百炼", provider: "dashscope", base_url: "https://dashscope.aliyuncs.com/compatible-mode/v1", model_hint: "例如 qwen 系列模型 ID（以百炼控制台为准）", types: ["chat", "reasoning", "image"], functions: ["requirement_parsing", "deep_reasoning", "guide_generation", "summarization", "assistant"] },
  { key: "zhipu", name: "智谱 AI", provider: "zhipu", base_url: "https://open.bigmodel.cn/api/paas/v4", model_hint: "填写 GLM 系列模型 ID（以智谱开放平台为准）", types: ["chat", "reasoning", "image"], functions: ["requirement_parsing", "deep_reasoning", "guide_generation", "summarization", "assistant"] },
  { key: "openai", name: "OpenAI", provider: "openai", base_url: "https://api.openai.com/v1", model_hint: "填写账号可用的模型 ID（以 OpenAI 文档为准）", types: ["chat", "reasoning", "multimodal", "image"], functions: ["requirement_parsing", "deep_reasoning", "guide_generation", "summarization", "assistant"] },
  { key: "custom", name: "其他 OpenAI 兼容接口", provider: "custom", base_url: "", model_hint: "填写兼容 /chat/completions 的模型 ID", types: ["chat", "reasoning", "multimodal", "image", "video", "embedding"], functions: ["requirement_parsing", "deep_reasoning", "guide_generation", "summarization", "assistant"] },
];

export const PLANNER_FUNCTION_LABELS: Record<string, string> = {
  requirement_parsing: "旅游需求理解",
  deep_reasoning: "深度推理",
  guide_generation: "攻略生成",
  summarization: "信息总结 / 目的地研究",
  assistant: "AI 对话助手",
  image_generation: "图片生成",
  video_generation: "视频生成（预留）",
  embedding: "向量嵌入（预留）",
};
