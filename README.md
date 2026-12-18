# HomeWatch · 家庭监控与智控中心

一款轻量、高颜值、开箱即用的自托管家庭基础设施监视与智能家居控制面板，采用 **Liquid Glass（液态玻璃）** 单屏交互设计，单容器部署，支持桌面端与手机端自适应。

所有设备均在网页后台直接填写地址与账号密码即可接入，无需手写 YAML 配置文件。

## 界面预览

<table>
  <tr>
    <td align="center"><img src="docs/screenshots/01-dashboard.jpg" width="210" alt="首页总览" /><br /><sub>首页总览（天气 · 爱快 · 飞牛 NAS）</sub></td>
    <td align="center"><img src="docs/screenshots/02-smarthome-lights.jpg" width="210" alt="全屋灯光与灯带调光色温" /><br /><sub>全屋灯光与灯带亮度/色温控制</sub></td>
    <td align="center"><img src="docs/screenshots/03-webrtc-intercom.jpg" width="210" alt="WebRTC 实时直播与语音对讲" /><br /><sub>WebRTC 实时直播与双向语音对讲</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="docs/screenshots/04-playback-timeline.jpg" width="210" alt="竖向时间轴丝滑回放" /><br /><sub>仿 Frigate 竖向时间轴拖动红线回放</sub></td>
    <td align="center"><img src="docs/screenshots/05-devices-admin.jpg" width="210" alt="网页后台设备管理" /><br /><sub>网页后台一键添加设备</sub></td>
    <td></td>
  </tr>
</table>

## 核心特性

- **Frigate 监控全功能**：
  - 小屏多路实时预览 + 点击放大 **WebRTC 低延迟直播** 与 **双向语音对讲**（内置自动自签名 HTTPS 服务，满足浏览器麦克风安全上下文）；
  - **仿 Frigate 原生竖向时间轴回放**：直接上下拖动红线跟手预览（3 槽位相邻小时预览 MP4 预加载 + 14ms WebP 实时帧 + 边缘自动翻滚），主画面走 Frigate 原生 HLS VOD（含签名媒体令牌，完美兼容手机浏览器与 H.265/HEVC）；
  - **AI 目标检测画廊**：按「人 / 车 / 动物」分类快速检索并播放事件录像。
- **Home Assistant 智能家居实时控制**：
  - 全屋灯光快控（支持普通开关 + **可调光/色温灯带亮度与 3000K–6500K 连续光谱色温调节**）；
  - 核心家电直控（晾衣架升降、空气净化器风速、小爱音箱/电视播放暂停与丝滑音量条、空调/热水器调温、冰箱温控与室内环境实时卡片）；
  - 支持首页卡片「删减 / 定制 / 重命名」。
- **爱快（iKuai）软路由（支持 v3 / v4 API）**：CPU、内存、温度、实时上下行网速、连接数、在线终端数与运行状态。
- **飞牛 NAS（fnOS / 任意 Linux）**：通过 SSH 自动采集 CPU、内存、温度（CPU / 硬盘）、实时网速、存储与 Docker 运行状态。
- **独立城市天气**：输入任意国内城市（支持县/区/旗）即刻显示实时天气与 4 日预报。
- **内置 HTTP + HTTPS 双协议同时运行**：单个容器默认同时开启 HTTP（`8099`）与自动自签名 HTTPS（`8443`，冲突自动顺延 `8444`），局域网日常直连免证书弹窗，需要语音对讲时一键切换内置 HTTPS 即可调用麦克风。
- **多账号权限管理**：区分**管理员账号**（可增删/定制设备与管理账号）与**普通账号**（仅查看监控与控制家电，不可删改设备），所有凭据经 Fernet 加密持久化在 SQLite。

---

## 飞牛 NAS（fnOS）一键复制部署（推荐）

无需下载源码或手动编译，直接在 **飞牛 Web 面板 → Docker → Compose → 新增项目** 中：
1. 项目名称填写 `homewatch`，路径选择一个空目录（如 `/我的文件/homewatch`）；
2. 选择「创建 `docker-compose.yml`」，**直接复制粘贴下方配置**；
3. 点击「确定」并勾选立即构建/启动，等待拉取镜像完成即可！

```yaml
services:
  homewatch:
    image: ghcr.io/gyt799-cpu/homewatch:latest
    container_name: homewatch
    restart: unless-stopped
    network_mode: host
    volumes:
      - ./data:/data
    environment:
      - TZ=Asia/Shanghai
      - HW_PORT=8099
      - HW_HTTPS_PORT=8443
      - HW_ADMIN_USER=admin
      - HW_ADMIN_PASSWORD=admin
      - HW_RETENTION_DAYS=7
      - HW_METRIC_SAVE_INTERVAL=30
```

> **部署完成后访问**：
> - 网页地址：`http://<你的飞牛IP>:8099`
> - 语音对讲 HTTPS 地址：`https://<你的飞牛IP>:8443`（若 8443 被占用会自动顺延至 8444，在直播页点「切换 HTTPS 对讲」可自动跳转）
> - 默认管理员账号：`admin` / 密码：`admin`（首次登录后请在「设置」修改密码）

### 其他 Linux / 群晖 / Docker 主机部署

```bash
mkdir -p homewatch && cd homewatch
# 下载 docker-compose.yml 后直接启动
docker compose up -d
```

### 从源码本地构建部署

```bash
git clone https://github.com/gyt799-cpu/homewatch.git
cd homewatch
docker compose -f docker-compose.build.yml up -d --build
```

---

## 各类设备接入说明

| 设备类型 | 地址填写示例 | 认证方式 | 注意事项 |
| --- | --- | --- | --- |
| **Frigate 监控** | `http://192.168.1.20:5000` 或 `https://192.168.1.20:8971` | 5000 端口留空；8971 端口填登录账号密码 | 实时流、语音对讲、HLS 回放与事件均由后端统一代理 |
| **Home Assistant** | `http://192.168.1.30:8123` | 推荐用户名留空、密码栏填「长期访问令牌」 | 若开启了 MFA 两步验证，必须使用长期访问令牌 |
| **爱快软路由** | `https://192.168.1.1` 或 `http://192.168.1.1` | 爱快 4.x 支持 API 令牌；3.x/4.x 均支持后台账号密码 | 建议使用只读子账号或个人 API 令牌 |
| **飞牛 NAS** | `192.168.1.40` 或 `192.168.1.40:22` | SSH 用户名 + 密码 | 需先在飞牛「系统设置 → SSH」开启 SSH |

## 环境变量说明

| 变量名 | 默认值 | 说明 |
| --- | --- | --- |
| `HW_PORT` | `8099` | HTTP 服务监听端口 |
| `HW_HTTPS_PORT` | `8443` | 内置自签名 HTTPS 服务监听端口（用于语音对讲，冲突自动顺延；设为 `0` 关闭） |
| `HW_ADMIN_USER` | `admin` | 首次启动创建的管理员用户名 |
| `HW_ADMIN_PASSWORD` | `admin` | 首次启动创建的管理员密码 |
| `HW_DATA_DIR` | `/data` | SQLite 数据库、自签名证书与密钥存放目录 |
| `HW_RETENTION_DAYS` | `7` | 历史曲线数据保留天数 |
| `HW_METRIC_SAVE_INTERVAL` | `30` | 历史指标落盘最小间隔（秒） |
| `HW_SECRET_KEY` | 自动生成 | 令牌签名与凭据加密密钥（自动持久化在 `/data/secret.key`） |

## 开源协议

[MIT License](LICENSE)
