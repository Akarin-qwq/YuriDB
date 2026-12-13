# R2 发布配置指南（publish_r2.py 配套）

写给老大照着配的，10 分钟搞定。配完 `python pipeline/build/publish_r2.py --dry-run` 验证。

## 1. 创建 R2 Bucket

1. 登录 [Cloudflare Dashboard](https://dash.cloudflare.com/) → 左侧 **R2 Object Storage**
2. 第一次用会要求开通 R2（免出口流量费，10GB/月免费额度，绑定支付方式即可，不会扣费）
3. **Create bucket** → 名字填 `yuridb`（或自定义，跑脚本时用 `--bucket` 传同名）
4. Location 选 **APAC**（亚太，国内访问延迟低）
5. 默认设置即可，**不要开** Public Access（我们走自定义域或直接客户端拉取）

## 2. 生成 API Token（S3 兼容凭据）

1. R2 页面右侧 **Account Details** → **API Tokens**（或 dash 顶部 R2 → Manage R2 API Tokens）
2. **Create API Token** → 权限选 **Object Read & Write**
3. Scope 选 **Apply to specific buckets only** → 勾 `yuridb`（最小权限）
4. 创建后页面会给出三样东西，**只显示一次**，立刻保存：

| Dashboard 字段 | 环境变量 |
|---|---|
| Access Key ID | `R2_ACCESS_KEY_ID` |
| Secret Access Key | `R2_SECRET_ACCESS_KEY` |
| Account ID（页面右上角/URL 里也有） | `R2_ACCOUNT_ID` |

## 3. 配置环境变量（Windows）

PowerShell（当前会话临时用）：

```powershell
$env:R2_ACCOUNT_ID = "你的账户ID"
$env:R2_ACCESS_KEY_ID = "你的AccessKeyID"
$env:R2_SECRET_ACCESS_KEY = "你的SecretAccessKey"
python pipeline/build/publish_r2.py --dry-run
```

永久写入（用户级，新开终端也生效）：

```powershell
[Environment]::SetEnvironmentVariable("R2_ACCOUNT_ID", "你的账户ID", "User")
[Environment]::SetEnvironmentVariable("R2_ACCESS_KEY_ID", "你的AccessKeyID", "User")
[Environment]::SetEnvironmentVariable("R2_SECRET_ACCESS_KEY", "你的SecretAccessKey", "User")
```

> ⚠️ 凭据别写进任何仓库文件 / 截图 / 聊天记录。Token 泄露了就去 R2 API Tokens 页面滚动（roll）一把。

## 4. 发布命令

```bash
# 试运行（只打印上传计划，不动远端）
python pipeline/build/publish_r2.py --dry-run

# 正式发布（增量：只传 sha256 变化的文件）
python pipeline/build/publish_r2.py

# 换 bucket 名
python pipeline/build/publish_r2.py --bucket my-yuridb

# 强制全量重传
python pipeline/build/publish_r2.py --all
```

R2 里的目录结构（3.3 节布局）：

```
yuridb/
├── latest/manifest.json          # max-age=300，客户端从这里发现新版本
└── v2026-12-13/
    ├── manifest.json             # Immutable
    ├── yuridb.sqlite.gz
    ├── index/catalog.min.json.gz
    ├── index/tags.json.gz
    └── details/shards/shard_00.json.gz ... shard_ff.json.gz
```

## 5. CORS 配置（静态站要从浏览器直接拉取时才需要）

Bucket → **Settings** → **CORS Policy** → 编辑为：

```json
[
  {
    "AllowedOrigins": ["*"],
    "AllowedMethods": ["GET", "HEAD"],
    "AllowedHeaders": ["*"],
    "MaxAgeSeconds": 86400
  }
]
```

> `AllowedOrigins` 上线后建议收紧为静态站的实际域名（如 `["https://yuridb.example.com"]`）；
> 开发期用 `*` 方便本地调试。R2 默认不允许跨域 GET，不配 CORS 浏览器 fetch 会报 CORS 错误。

## 6. 公开访问方式（二选一）

- **r2.dev 子域**（开发用）：Bucket → Settings → Public access → Allow，得到
  `https://pub-<hash>.r2.dev/latest/manifest.json`。有速率限制，别用于生产。
- **自定义域**（生产）：Bucket → Settings → Custom Domains → 绑一个托管在同账号 CF 的域名，
  走 CF CDN 缓存，无速率限制。

## 7. rclone 备选方案（不想装 boto3 / 想手动同步时）

安装 rclone 后 `rclone config` 新建 remote，类型选 **Cloudflare R2**（`rclone config create r2 s3 ...` 或按向导填）：

```powershell
# 交互式向导：rclone config → n → 命名 r2 → s3 →
#   access_key_id / secret_access_key 填 R2 Token 的两组 key
#   endpoint 填 https://<ACCOUNT_ID>.r2.cloudflarestorage.com

# 全量上传（--size-only 用体积做增量判断，速度快）
rclone copy dist r2:yuridb/v2026-12-13 --size-only --transfers 8

# latest/manifest.json 单独传（不 Immutable）
rclone copyto dist\manifest.json r2:yuridb/latest/manifest.json

# 查看远端
rclone ls r2:yuridb/latest
```

> rclone 的 Cache-Control 需要在 remote 上配 `--header` 或用 `rclone Rcat` 带 metadata；
> 简单起见可以直接用 `rclone copy --header-upload "Cache-Control: max-age=31536000, immutable"`。
> 注意 rclone 方案没有 sha256 diff 能力（R2 不支持 --checksum 上传校验），只是体积级增量。
> 正式发布推荐还是 publish_r2.py（sha256 级增量 + Cache-Control 精确控制）。

## 8. 客户端拉取约定（给 MCP / 静态站）

```
GET {base}/latest/manifest.json        # max-age=300，拿 version + files[].sha256
GET {base}/v<version>/<path>           # 对比本地缓存的 sha256，只下载变化的文件
```

- `yuridb.sqlite.gz` 下载后解压到本地缓存目录（如 `~/.cache/yuridb/`）直接 sqlite3 打开
- shards 按 `md5(entity_id)[:2]` 路由：`details/shards/shard_<xx>.json.gz` 单片 ≤ 0.3MB，按需秒开
- 版本目录 Immutable，本地缓存永不失效，只需按 sha256 增量更新
