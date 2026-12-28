# 02 · 数据库设计与 API 接口

> 完整可执行 DDL 见 [`database-schema.sql`](database-schema.sql)（由 `backend/app/db.py` 的 `SCHEMA` 导出，两者保持一致）。SQLite 运行于 WAL 模式并开启外键约束。

## 1. 数据库设计

### 1.1 ER 关系图

```mermaid
erDiagram
  users ||--o{ trips : "owner_id"
  users ||--o{ trip_members : "user_id"
  trips ||--o{ trip_members : "trip_id"
  trips ||--o{ plans : "trip_id"
  trips ||--o{ expenses : "trip_id"
  trips ||--o{ assistant_messages : "trip_id"
  users ||--o{ knowledge_items : "user_id"
  knowledge_items ||--o| knowledge_local_embeddings : "item_id (local BGE cache)"
  users ||--|| user_preferences : "user_id"
  users ||--o{ media_assets : "user_id"
  users ||--o{ assistant_messages : "user_id"
  destinations ||--o{ pois : "destination_id"
  destinations ||--o{ foods : "destination_id"
  destinations ||--o{ stay_areas : "destination_id"
  destinations ||--o{ research_reports : "destination_id"
  destinations ||--o{ trips : "destination_id"
  trips ||--o{ media_assets : "trip_id (optional)"
  function_routes }o--|| models : "model_id (logical, nullable)"
  plans ||--o{ expenses : "plan_id (optional)"
```

### 1.2 表清单与职责

| 表 | 职责 | 关键字段 / 约束 |
| --- | --- | --- |
| `users` | 账号、角色与状态 | `username` 唯一不区分大小写（COLLATE NOCASE）；`role` ∈ admin/member；`password_hash` 为 PBKDF2 格式；`is_active` |
| `settings` | 全局服务配置（JSON 字符串） | `key='services'`；敏感项保存为 `*_enc`（Fernet 密文） |
| `models` | 大模型 / 图片 / 预留模型配置 | `base_url`（公网校验后保存；内置本地模型为 `local-ai://gateway`）、`provider`（内置本地模型为 `local-ai`，无 API Key）、`api_key_enc`、`model_id`、`model_type` ∈ chat/reasoning/multimodal/image/video/embedding；`functions`(JSON 数组)、`params`(JSON)、`enabled`、`is_default`、`priority`、`last_test_*` |
| `function_routes` | 功能到模型的显式路由 | `function_name` 主键；`model_id` 可空（空=自动选择） |
| `destinations` | 目的地城市档案 | `name` 唯一；`lat/lon`；`description/history_culture/best_season/transport_overview/tips`；`is_seed` 区分种子/动态研究；来源、可信度、`last_verified_at` |
| `pois` | 景点档案 | 名称、类别、地址、坐标、开放时间、门票（文本 + 数值）、预约要求与说明、交通、建议时长、适合人群(JSON)、亮点、问题、来源（名称/URL/优先级）、可信度、最后核实、`indoor`、`crowd_level`、`tags`/`scores`(JSON)、`closed_weekday`(0=周一)、`best_time` |
| `foods` | 餐饮/老字号/美食街 | 名称、类型（老字号/本地小吃/美食街/市井/面馆/夜市等）、片区、坐标、简介、价格区间、人均、来源与可信度 |
| `stay_areas` | 住宿片区（非具体酒店） | 名称、理由、价位等级、参考均价（元/间/晚）、坐标、标签(JSON) |
| `research_reports` | 每次实时研究的结果 | `sections`(JSON)、`sources`(JSON)、`summary`、`engine`（search_only 或 `search+llm:模型`）、`created_by`、`created_at` |
| `trips` | 行程主表 | `owner_id`、标题、目的地、出发日期、天数、`travelers`(JSON，含成员名单 `member_names`)、`constraints`(JSON，完整需求与偏好)、`selected_plan_id`、`share_enabled`/`share_token`、`cover_image`、`version` |
| `plans` | 方案（每行程 A/B/C 及融合方案 F） | `code`、`name`、`style`、`summary`、`highlights`、`analysis`（8 维评分/优缺点/适合人群/AI 点评）、`itinerary`（每日时间线 JSON）、`budget`（分类预算、总计/人均、假设）、`accommodation`、`notes`、`alternatives`、`total_score`、`ai_enhanced`/`ai_model` |
| `trip_members` | 行程协作权限 | UNIQUE(`trip_id`,`user_id`)；`role` ∈ viewer/editor |
| `expenses` | 实际消费记录 | 类别、标题、金额、付款人、分摊人(JSON)、日期、备注、创建人 |
| `knowledge_items` | 个人旅行知识库 | `type` ∈ city/poi/restaurant/note/photo/preference/trip；`tags`(JSON)、`rating`、`metadata`(JSON)、`image_path`、`embedding`（192 维 JSON 数组） |
| `knowledge_local_embeddings` | 内置本地 BGE 模型的知识库向量缓存（V1.0 本地模型更新新增，已有数据库启动时自动建表，无破坏性迁移） | `item_id` 主键并引用 `knowledge_items(id)` 级联删除；`user_id`、`model`（`bge-small-zh-v1.5`）、`dim`、`content_hash`（条目文本哈希，变更即失效重算）、`embedding`（512 维 JSON 数组）、`updated_at` |
| `user_preferences` | 用户旅行偏好 | `likes`/`dislikes`(JSON)、`pace`、`dietary`、`notes` |
| `assistant_messages` | 助手对话历史 | `trip_id` 可空（通用问答）、`role`、`content`、`actions`(JSON，真正执行的动作记录)、`model` |
| `media_assets` | AI 生成图片图库 | `file_path`（`/uploads/generated/...`）、提示词、风格、画幅、模型、关联行程 |
| `plugins_state` | 插件启用状态 | `plugin_id` 主键、`enabled` |
| `hiking_routes` | 内置全国徒步路线库（徒步专题 / AI 助手推荐与徒步日） | `slug` 唯一；`region/province/city/nearby_destination`；`distance_km`、`elevation_gain_m`、`duration_hours`、`suggested_days`、`duration_note`、`difficulty`（easy/moderate/hard/expert）、`rating`/`popularity`/`rating_source`；`highlights/description/tips/warnings/access`、`tags`(JSON)、`is_loop`、`waypoints`(JSON)、`segments`(JSON 轨迹折线，[lon,lat])、`elevation_profile`(JSON)、`osm_id`、`source_name/source_url/source_license`、`is_seed` |

### 1.3 数据完整性、索引与保留策略

- 外键：`pois/foods/stay_areas/research_reports/trips` 引用 `destinations`（`ON DELETE CASCADE` 或 `SET NULL`）；`plans/trip_members/expenses/assistant_messages` 引用 `trips`（删除行程级联清理）；`knowledge_items/media_assets/user_preferences/assistant_messages` 引用 `users`。
- 索引：`idx_pois_destination`、`idx_foods_destination`、`idx_research_destination`、`idx_trips_owner`、`idx_plans_trip`、`idx_expenses_trip`、`idx_knowledge_user`、`idx_assistant_user`、`idx_kle_user`（`knowledge_local_embeddings(user_id)`）、`idx_hiking_region`/`idx_hiking_province`/`idx_hiking_rating`（`hiking_routes`）。
- 唯一性：`users.username`、`destinations.name`、`trips.share_token`、`trip_members(trip_id,user_id)`、`function_routes.function_name`、`plugins_state.plugin_id`、`settings.key`。
- JSON 字段：由服务层 `json.dumps(..., ensure_ascii=False)` 写入、`json.loads` 读取；非法 JSON 在读取端安全降级。
- 种子数据：启动时仅在对应种子城市不存在时写入（10 城）；用户删除种子城市后重启会重新种子。用户不可经 API 修改种子档案。
- 备份：数据库一致性快照 + `uploads` + `secret.key` 加密为 `.atpbak`，不是直接拷贝 WAL 文件。

### 1.4 多用户与权限模型

| 角色/关系 | 权限 |
| --- | --- |
| 管理员 `users.role=admin` | 管理模型、服务配置、云同步、备份恢复、用户权限、插件、日志、更新检查；同时拥有普通用户能力 |
| 成员 `member` | 创建/管理自己的行程、预算、知识库、图片；可在模型页只读查看；可使用助手、目的地研究、导出 |
| 行程 owner | 编辑、选择/融合方案、增删协作者、开启/关闭公开分享、删除行程、设置封面 |
| 行程 editor | 查看、编辑方案与预算、记录消费、使用助手改行程；不能删除行程/管理协作者/删除行程 |
| 行程 viewer | 只读查看与导出；不能修改方案、预算或分享；助手仅回答，不执行修改 |
| 公开访客（`/s/:token`） | 仅查看公开开启后当前已选方案、预算概览、注意事项与导出；不暴露模型、设置、知识库 |

## 2. API 接口设计

- 基础路径：`http://127.0.0.1:<端口>/api`；交互式 OpenAPI 文档：`/api/docs`（运行时）。
- 认证：除 `/api/health`、`/api/auth/setup-status|register|login`、`/api/public/*` 外均需 `Authorization: Bearer <JWT>`。
- 请求/响应：JSON（导出与备份下载除外；照片上传与备份恢复使用 `multipart/form-data`）。
- 统一错误格式：
  ```json
  {"detail": {"code": "invalid_url", "message": "接口地址不可用：已拒绝访问非公网地址：127.0.0.1"}}
  ```
  常见状态码：400 业务错误、401 未登录/过期、403 权限不足、404 不存在或无权访问、409 重复、413 文件过大、422 参数/业务校验失败、502/504 上游服务失败/超时。
- 分页：V1.0 列表接口使用 `limit`（日志/助手历史）或全量返回（行程/目的地/知识库规模有限）。

### 2.1 认证与用户

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/api/auth/setup-status` | 公开 | 是否已有用户、用户数、版本 |
| POST | `/api/auth/register` | 公开 | 注册；首位用户成为管理员；返回 token 与用户 |
| POST | `/api/auth/login` | 公开 | 登录；停用账号返回 403 |
| GET | `/api/auth/me` | 登录 | 当前用户 |
| PUT | `/api/auth/profile` | 登录 | 修改显示昵称 |
| POST | `/api/auth/change-password` | 登录 | 校验原密码后修改 |
| GET | `/api/users` | 管理员 | 用户列表 |
| PUT | `/api/users/{user_id}` | 管理员 | 角色/启用状态/昵称；保护最后管理员与当前管理员 |

### 2.2 模型管理

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/api/models` | 登录 | 模型列表（Key 掩码）、路由表、功能与类型字典；读取前会先尝试同步内置本地模型 |
| POST | `/api/models` | 管理员 | 新增模型；Base URL 经过 SSRF 校验；API Key 加密保存；`provider=local-ai` 被拒绝（422） |
| PUT | `/api/models/{id}` | 管理员 | 更新；`api_key` 为空保持不变，`clear_api_key=true` 清除；内置本地模型只允许改 `name/enabled/priority/params`，身份字段由系统保护 |
| DELETE | `/api/models/{id}` | 管理员 | 删除并清理指向它的路由；内置本地模型不可删除（422） |
| POST | `/api/models/{id}/test-connection` | 管理员 | 真实请求 `GET {base}/models`（404/405 回退最小对话调用）；内置本地模型检查固定网关健康状态与模型是否存在 |
| POST | `/api/models/{id}/test-call` | 管理员 | 真实最小对话调用「连接成功」 |
| POST | `/api/models/{id}/default` | 管理员 | 设为默认对话模型（非对话类型返回 422） |
| PUT | `/api/models/routes` | 管理员 | 设置功能路由 `{routes:{function:model_id|null}}` |
| GET | `/api/ai/status` | 登录 | 各功能可用模型、对话/生图是否就绪、`local_ai_available`（同步内置本地模型后返回） |
| GET | `/api/local-ai/status` | 登录 | 内置本地网关状态：`available/gateway/models/checked_at/error/hint/builtin_models/capabilities`（每项能力含 `present_in_gateway/registered_model_id/enabled`） |
| POST | `/api/local-ai/refresh` | 管理员 | 忽略缓存强制重新检测本地网关并同步内置模型注册（不覆盖用户停用状态） |

### 2.3 目的地、天气与地图

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/api/destinations?q=` | 登录 | 目的地列表/搜索（含景点/餐饮/研究次数） |
| GET | `/api/destinations/{id}` | 登录 | 档案包：destination、pois、foods、stay_areas、latest_research（含 tier_counts 计算）、counts、disclaimer |
| POST | `/api/destinations/{id}/research` | 登录 | 实时研究（6 组检索 + 可选 LLM 摘要/抽取），保存报告并返回新 bundle |
| POST | `/api/destinations/quick-research` | 登录 | 输入城市名：已存在则研究；否则地理编码创建动态目的地并研究 |
| GET | `/api/weather?destination_id=&city=&lat=&lon=&start_date=&days=` | 登录 | 逐日预报、预警与建议 |
| GET | `/api/trips/{trip_id}/weather` | 行程可见 | 按行程目的地与日期查询天气 |
| GET | `/api/maps/config` | 登录 | 瓦片地址、地图提供方、是否配置高德 Key |
| POST | `/api/maps/route` | 登录 | `{points:[{lat,lon,name}],mode,city}` → 折线、里程、用时、分段、来源（osrm/amap/estimate）与警告 |
| GET | `/api/maps/geocode?q=` | 登录 | Open-Meteo 地理编码 |

### 2.4 AI 解析、助手与行程

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| POST | `/api/ai/parse` | 登录 | 仅解析需求（不创建行程）：`{text,use_ai}` → constraints/parsed_fields/missing_fields/warnings/method |
| POST | `/api/ai/assistant` | 登录 | `{message,trip_id?,plan_id?}` → reply/changed/applied_actions/trip/plan/suggestions |
| GET | `/api/ai/assistant/history?trip_id=&limit=` | 登录 | 对话历史；无 trip_id 返回通用问答历史 |
| POST | `/api/ai/speech` | 登录 | 内置本地 Piper 语音合成：`{text(1–1500),speed?}` → `audio/mpeg`（二进制，`X-TTS-Model` 头）；网关离线 503 `local_ai_unavailable` |
| POST | `/api/ai/vision` | 登录 | 内置本地 Qwen3-VL 多模态理解：`{prompt?,image_data_url?}`（PNG/JPG/WEBP，≤6MB）或 `{prompt?,video_data_url?}`（MP4/WEBM/MOV/MKV，≤8MB，二选一；网关 FFmpeg 抽 4 帧）→ `{reply,model,model_label,usage,kind}` |
| GET | `/api/trips` | 登录 | 我的 + 共享给我的行程 |
| POST | `/api/trips` | 登录 | `{prompt,constraints?,use_ai?}` → 解析、建目的地、生成 A/B/C、查天气、可选 LLM 文案、落库，返回详情与 `generation` |
| GET | `/api/trips/{id}` | 可见 | 行程详情（plans、members、constraints、access_role、share_token 若开启） |
| PUT | `/api/trips/{id}` | owner/editor | 修改标题、出发日期（同步各方案日期/星期）、状态、封面、公开分享、`travelers.member_names` |
| DELETE | `/api/trips/{id}` | owner | 删除行程及级联数据 |
| POST | `/api/trips/{id}/select-plan` | owner/editor | `{plan_id}` 采用方案 |
| PUT | `/api/trips/{id}/plans/{plan_id}` | owner/editor | 保存方案 itinerary/summary/highlights/accommodation 并重算预算/评分/注意事项 |
| POST | `/api/trips/{id}/plans/{plan_id}/replan` | owner/editor | `{day?,mode?,pace?,start_time?,preserve_order?}` 重排时间线 |
| POST | `/api/trips/{id}/plans/{plan_id}/items` | owner/editor | `{day,poi_id}` 添加景点；已存在/当天已满（无法在不超时下排入）返回 409/422 |
| PUT | `/api/trips/{id}/plans/{plan_id}/meals` | owner/editor | `{day,meal,food_id}` 更换午餐/晚餐并刷新时间线 |
| POST | `/api/trips/{id}/fuse` | owner/editor | `{plan_ids:[2-3 个]}` 按天融合、去重、重排、重算并采用 |
| POST | `/api/trips/{id}/members` | owner | `{username,role}` 添加/更新协作者 |
| DELETE | `/api/trips/{id}/members/{user_id}` | owner | 移除协作者 |
| GET | `/api/trips/{id}/budget?plan_id=` | 可见 | 预算 vs 实际、分摊余额与转账建议、消费列表 |
| POST | `/api/trips/{id}/expenses` | owner/editor | 记录消费；返回新 overview |
| DELETE | `/api/trips/{id}/expenses/{expense_id}` | owner/editor | 删除消费；返回新 overview |
| GET | `/api/trips/{id}/export?format=pdf|docx|word|xlsx|excel&plan_id=` | 可见 | 下载攻略文件（中文文件名 RFC 5987 编码） |
| POST | `/api/trips/{id}/import-knowledge` | 可见 | 将当前已选方案整理为一条 `trip` 知识记录（重复导入 409） |
| POST | `/api/trips/{id}/plans/{plan_id}/audio-guide` | 可见 | 每日语音导览：`{day?,text?,speed?}`；无 `text` 时按当天行程构造讲解，返回 `audio/mpeg`（`Content-Disposition: inline; filename*=UTF-8''...mp3`、`X-TTS-Model`）；日期不存在 404 |
| POST | `/api/trips/{id}/plans/{plan_id}/hiking` | owner/editor | 加入徒步日：`{route_id,day}`；仅支持 `suggested_days<=1` 的单日路线（多日 422 `multiday_route`）；重复 409 `duplicate`；替换当天原有景点为徒步项并安排往返接驳/早晚餐，重算预算评分；返回 `{trip,plan,hiking_insert:{day,replaced,title}}`；只读协作者 403 |
| GET | `/api/hiking/routes?q=&region=&province=&difficulty=&sort=&limit=` | 登录 | 徒步路线列表与筛选/排序（rating/popularity/days/distance/duration）+ 统计与筛选 facets + 数据说明 `data_note` |
| GET | `/api/hiking/routes/{route_id}` | 登录 | 路线详情：描述/提示/警告/到达方式、起终点 waypoints、轨迹折线 segments（[lon,lat] 数组）、海拔剖面 elevation_profile、OSM 来源与许可 |
| GET | `/api/hiking/recommendations?destination=&limit=&single_day=` | 登录 | 按“靠近目的地 + 推荐分/热度”推荐路线（含 `nearby`/`reason`） |
| POST | `/api/trips/{id}/plans/{plan_id}/...` | 见上 | （同上，无额外接口） |

### 2.5 知识库、媒体、系统与公开分享

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/api/knowledge?type=&q=&destination=&deep=` | 登录 | 列表；带 `q` 时使用向量检索并按相关度排序；`deep=true` 使用内置本地 BGE 512 维嵌入 + BGE 重排（较慢），响应含 `retrieval/dimension/reranked/local_ai_used/local_ai_fallback`；离线自动回退哈希向量并标注 |
| POST | `/api/knowledge` | 登录 | 新增记录，自动生成向量 |
| PUT / DELETE | `/api/knowledge/{id}` | 所有者 | 更新（重建向量）/ 删除 |
| POST | `/api/knowledge/upload-photo` | 登录 | 上传图片（≤8MB，真实图片校验）→ `/uploads/knowledge/kb/<uuid>.<ext>` |
| POST | `/api/knowledge/import-trip/{trip_id}` | 行程可见 | 从历史行程导入 |
| GET / PUT | `/api/knowledge/preferences` | 登录 | 读取/保存个人偏好 |
| GET | `/api/knowledge/stats` | 登录 | 总量、类型分布、城市、餐馆评分 Top |
| GET | `/api/media` / DELETE `/api/media/{id}` | 登录/所有者 | 图库列表 / 删除记录与本地文件 |
| POST | `/api/media/generate` | 登录 | 生图：`{prompt,style,ratio,trip_id?,set_as_cover?,reference_image?}`；`reference_image` 为 PNG/JPG/WEBP data URL（≤4MB），仅内置本地 Tiny-SD 支持，云端图片模型带参考图返回 422 `reference_unsupported` |
| POST | `/api/media/{id}/cover` | 行程 owner/editor | 设为行程封面 |
| GET / PUT | `/api/settings/services` | 管理员 | 服务配置（脱敏读取/校验更新） |
| GET | `/api/settings/public` | 登录 | 前端所需公开配置（瓦片、模型就绪状态等） |
| POST | `/api/sync/test` | 管理员 | WebDAV PROPFIND/OPTIONS 连接测试 |
| POST | `/api/sync/upload` | 管理员 | 生成加密快照并 PUT 到 WebDAV |
| POST | `/api/sync/download` | 管理员 | 从 WebDAV 下载、解密、校验、自动安全备份后恢复 |
| GET / POST | `/api/system/backups` | 管理员 | 列表 / 创建本地加密备份（`{passphrase}` 至少 6 位） |
| GET | `/api/system/backups/{filename}/download` | 管理员 | 下载 `.atpbak` |
| POST | `/api/system/backups/restore` | 管理员 | 上传 `.atpbak` + `passphrase` 恢复 |
| POST | `/api/system/backups/restore-local` | 管理员 | 从本地备份恢复 |
| DELETE | `/api/system/backups/{filename}` | 管理员 | 删除备份 |
| GET | `/api/system/info` / `/api/system/network` | 登录 | 版本、数据目录、数据库大小、局域网地址与端口 |
| GET | `/api/system/logs?lines=` | 管理员 | 脱敏日志尾部 |
| GET | `/api/system/update-check` | 管理员 | 按配置的更新源检查新版本 |
| GET / PUT | `/api/plugins` / `/api/plugins/{id}` | 管理员 | 插件列表 / 启用停用（仅可用插件） |
| GET | `/api/public/guide/{token}` | 公开 | 只读公开攻略 |
| GET | `/api/public/guide/{token}/export?format=` | 公开 | 公开攻略导出 |
| GET | `/api/health` | 公开 | 健康检查（Electron 启动探测与验收使用） |

### 2.6 关键请求/响应示例

**生成行程（节选）**

```http
POST /api/trips
Authorization: Bearer <token>
Content-Type: application/json

{
  "prompt": "我准备元旦和三个朋友去杭州玩三天，预算每人1500元，希望体验当地特色美食，不想去太商业化的网红景点，希望路线合理，不要每天走太多路。",
  "constraints": {"interests": ["美食", "本地体验"], "avoid": ["商业化", "网红", "长距离步行"]},
  "use_ai": true
}
```

响应（截断）：

```json
{
  "id": 1,
  "title": "杭州 3天2晚旅行计划",
  "destination_name": "杭州",
  "start_date": "2027-01-01",
  "days": 3,
  "travelers": {"count": 4, "children": 0, "elderly": 0, "group_type": "friends"},
  "constraints": {
    "destination": "杭州", "days": 3, "start_date": "2027-01-01", "travelers_count": 4,
    "budget_per_person": 1500.0, "pace": "relaxed", "transport": "public_transit",
    "interests": ["美食", "本地体验"], "avoid": ["商业化", "网红", "长距离步行"], "must_visit": []
  },
  "selected_plan_id": 1,
  "plans": [
    {
      "id": 1, "code": "A", "name": "经典景点路线", "style": "classic", "total_score": 7.5,
      "budget": {"estimated_per_person": 1411.0, "estimated_total": 5644.0, "within_budget": true},
      "itinerary": {"days": [{"day": 1, "date": "2027-01-01", "weekday": "周五", "items": []}]},
      "analysis": {"dimensions": {"experience": {"label": "旅行体验", "score": 8.7}}}
    }
  ],
  "generation": {
    "parse": {"method": "rules", "parsed_fields": ["destination", "start_date", "days"]},
    "warnings": ["按节假日关键词推算出发日期为 2027-01-01，具体放假安排请以国务院办公厅公告为准。"],
    "ai_enhanced": false, "planner": "constraint-engine-v1"
  }
}
```

**助手修改行程（节选）**

```json
POST /api/ai/assistant
{"message": "把第二天的行程和第三天交换一下", "trip_id": 1}

{
  "reply": "已将第 2 天和第 3 天的行程互换（日期保持不变，内容整体对调）。",
  "changed": true,
  "applied_actions": [{"type": "swap_days", "description": "交换第 2 天与第 3 天的全部行程内容（日期位置保持不变）", "detail": {"day_a": 2, "day_b": 3}}],
  "model": null, "trip_id": 1, "plan_id": 1,
  "trip": {"...": "更新后的完整行程详情"},
  "plan": {"...": "更新后的当前方案"}
}
```

**错误示例**

```json
POST /api/models
{"name": "本地模型", "base_url": "http://127.0.0.1:11434/v1", "model_id": "x", "api_key": "..."}

HTTP 422
{"detail": {"code": "invalid_url", "message": "接口地址不可用：已拒绝访问非公网地址：127.0.0.1"}}
```
