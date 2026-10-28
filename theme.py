"""主题与设计常量:颜色、字号、尺寸、动画时长全部集中于此,组件不得内联色值。

皮肤:纸感浅色(选型稿 design/皮肤总览.html 01 号,用户选定):
暖白纸底 + 细灰线 + 少量橙强调,Notion 式文档安静气质,白天不刺眼。
窗体 296x218(用户指定,默认置于主屏右下、ZCode 窗口右下空白区)。
"""

# —— 画布 ——
CARD_W, CARD_H = 296, 218      # 卡片内容尺寸(底部留一行"当前对话")
SHADOW_PAD = 14                # 窗口四周透明边距:容纳落地投影的绘制空间
WIN_W, WIN_H = CARD_W + SHADOW_PAD * 2, CARD_H + SHADOW_PAD * 2
RADIUS = 10
BORDER_W = 1

# —— 投影 ——
C_SHADOW = "#37352f"           # 投影色(暖灰黑,随卡片主文字色)
A_SHADOW_MAX = 0.047           # 贴卡处 alpha,向外逐层递减(贴近设计稿 5% 柔影)

# —— 颜色(纸感全实色,无需半透明件) ——
C_CARD_BG = "#fdfcf9"          # 卡片底(暖白纸)
C_CARD_BORDER = "#e9e5dc"      # 卡片描边(细灰线)
C_DIVIDER = "#eeece5"          # 分隔线/占比条底
C_TEXT_BIG = "#37352f"         # 今日大数字
C_TEXT_HEAD = "#5f5e5b"        # 顶行标题
C_TEXT_LABEL = "#a39d90"       # 标签灰(输入/输出/缓存/今日TOKENS)
C_TEXT_DIM = "#a39d90"         # 次要灰(次数)
C_TEXT_VALUE = "#37352f"       # 三列数值/模型名
C_TEXT_MODEL_VAL = "#37352f"   # 模型数值
C_ERROR = "#d4442e"            # 异常态:呼吸灯与状态文字(红橙)
C_RATE_ACTIVE = "#d4442e"      # 模型行速率:该模型正在生成(样本仍新鲜)时的红
                               # (与 C_ERROR 同色值、语义独立:日后要区分可单独调)
C_ACCENT = "#d9730d"           # 强调橙:呼吸灯/飘字/第一模型
C_MODEL2 = "#0f7b6c"           # 第二模型(青绿)
C_MODEL3 = "#2383e2"           # 第三模型(蓝)
MODEL_COLORS = (C_ACCENT, C_MODEL2, C_MODEL3)

# —— 字号(px) ——
FS_BIG = 26          # 今日大数字
FS_INC = 13          # 大数字飘字
FS_HEAD = 12         # 顶行"9月14日 周一 08:59"
FS_REQ = 10.5        # 顶行"…次"
FS_CAP = 9.5         # "今日 TOKENS"
FS_MI_K = 10.5       # 三列标签
FS_MI_V = 12.5       # 三列数值
FS_PCT = 9           # 缓存行占比小字(缀在完整数字右侧)
FS_INC2 = 10         # 右栏飘字
FS_MNAME = 12        # 模型名
FS_MVAL = 13.5       # 模型数值
FS_CUR = 11          # 底部"当前对话"行(标题/标签/数字混排;只显示总计+缓存占比)

# —— 字体族 ——
F_MONO = "Consolas"           # 数字/代码感文本
F_UI = "Microsoft YaHei"      # 中文界面文本

# —— 动画(ms) ——
POLL_MS = 1500                # 数据轮询间隔
TWEEN_MS = 800                # 数值补间
INC_RISE_MS = 1400            # 大数字飘字生命周期
INC2_RISE_MS = 1200           # 右栏飘字生命周期
BAR_MS = 900                  # 占比条过渡
BREATH_MS = 2400              # 呼吸灯周期
FRAME_MS = 33                 # 重绘帧间隔(~30fps)

# —— 增量摊放(drip.py):每段增量按其产生时长分步释放,数字常跳、落后有界 ——
SMOOTH_TICK_MIN_MS = 1_000     # 释放节拍下限
SMOOTH_TICK_MAX_MS = 3_000     # 释放节拍上限(按时长上限折算跳数保证放完)
SMOOTH_MAX_DURATION_MS = 600_000  # 单段摊放时长封顶 10 分钟(隔夜不无限拖)
SMOOTH_JITTER_MIN = 0.7        # 每跳释放量抖动下限(×均分值),防相邻跳重样
SMOOTH_JITTER_MAX = 1.3        # 每跳释放量抖动上限

# —— 套餐额度(tab 2:OpenCode Go 三窗口) ——
QUOTA_POLL_MS = 60_000        # 额度轮询间隔(外部接口,低频;失败不忙等)
QUOTA_MAX_AGE_S = 180         # 距上次成功超过该秒数 → 标"数据陈旧"(容忍连续两次失败)
QUOTA_WARN_PCT = 90           # 已用百分比达到此值 → 大数字转警示色
FS_TAB = 9.5                  # 顶行 tab 标签
FS_Q_PCT = 13.5               # 额度百分比(与模型数值同档)
FS_Q_CD = FS_Q_PCT            # 额度重置倒计时:与百分比同字号(用户要求),仅颜色/字重更弱

# —— 生成速率(tab 0:顶行当前速率 + 模型行各自速率) ——
RATE_FRESH_MS = 60_000        # 样本有效期:顶行超过此值判"空闲";模型行同时不再
                              # 算"正在生成"(转灰),但仍显示最后一次的读数
RATE_MODEL_CANDIDATES = 3     # 每个模型取的近期候选条数(返回行数只随模型数增长)
RATE_UNIT = "t/s"             # 顶行当前速率的单位(模型行槽位有限,按约定不带)
FS_TTFT = 10.5                # 模型行首字耗时(速率左侧的辅助读数,小一号才放得下)

# —— 配置窗口(托盘右键「配置…」:套餐 API Key;独立窗口,不占卡片空间) ——
KEYWIN_W = 400                # 内容宽(与卡片同圆角/同投影处理,窗口四周另加 SHADOW_PAD)
KEYWIN_ROW_H = 26             # 来源选项行高
KEYWIN_ROWS_MAX = 9           # 一次最多显示的行数,超出用滚轮翻看
FS_SET_TITLE = 12             # 窗口标题
FS_SET_EACH = 11              # 选项行主文字(与卡片当前对话行同档)
FS_SET_HINT = 9               # 说明小字/选项行附注(与卡片占比小字同档)
KEYWIN_BTN_W, KEYWIN_BTN_H = 64, 26   # 保存 / 取消

# —— 数据源 ——
DB_PATH = None                # 由 reader 模块按用户主目录解析,此处不留路径常量
