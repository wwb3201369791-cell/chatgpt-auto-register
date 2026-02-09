# ChatGPT Auto Register

🤖 自动批量注册 ChatGPT 账号的工具，基于 nodriver（无检测浏览器自动化）。

## ✨ 特性

- 🔒 **无硬编码隐私** - 配置从 `.env` 文件加载
- ⚡ **异步优化** - 使用 aiohttp 异步请求
- 📦 **模块化设计** - 清晰的代码结构
- 🔄 **自动重试** - 失败自动重试机制
- 📊 **结果导出** - 自动保存到 CSV

## 🚀 快速开始

### 1. 克隆仓库

```bash
git clone https://github.com/wwb3201369791-cell/chatgpt-auto-register.git
cd chatgpt-auto-register
```

### 2. 安装依赖

```bash
pip install nodriver aiohttp python-dotenv
```

### 3. 配置 API

```bash
cp .env.example .env
```

编辑 `.env` 文件，填入你的临时邮箱 API 配置：

```ini
TEMP_EMAIL_API=https://your-email-api.example.com
ADMIN_PASSWORD=your_password
```

> ⚠️ 你需要自己搭建或使用第三方临时邮箱 API 服务

### 4. 运行

```bash
# 注册 1 个账号（默认有头模式）
python run_register.py

# 注册 5 个账号
python run_register.py -n 5

# 无头模式（不显示浏览器）
python run_register.py -n 3 --headless
```

## ⚙️ 配置说明

| 配置项 | 说明 | 默认值 |
|--------|------|--------|
| `TEMP_EMAIL_API` | 临时邮箱 API 地址 | **必填** |
| `ADMIN_PASSWORD` | API 密码 | **必填** |
| `BATCH_COUNT` | 注册数量 | 1 |
| `HEADLESS` | 无头模式 | false |
| `MAX_RETRIES` | 最大重试次数 | 3 |
| `RETRY_DELAY` | 重试间隔(秒) | 5 |
| `OUTPUT_FILE` | 输出文件 | registered_accounts.csv |

## 📁 项目结构

```
chatgpt-auto-register/
├── run_register.py      # 主程序
├── .env.example         # 配置模板
├── .gitignore
└── README.md
```

## 📝 输出示例

注册成功的账号会保存到 `registered_accounts.csv`：

```csv
时间,邮箱,密码,状态
2024-02-09 21:52:59,chatgpt_abc123@example.com,Xy9@kLm#2pQr,success
```

## ⚠️ 免责声明

本工具仅供学习和研究使用。使用本工具进行任何违反 OpenAI 服务条款的行为，后果自负。

## 📄 License

MIT License
