"""Combine compatible photo details and distribute alternatives across photographs."""
import json

# Alternatives are used once per photograph. Details in STACK can coexist.
CATEGORIES = {
    "景别": "面部特写 头肩近景 胸像 半身 七分身 全身 环境远景",
    "机位": "平视 略俯拍 低机位仰拍 侧面 三分之二侧面 肩后视角 高位俯视",
    "拍摄方式": "朋友随手拍 手机前置自拍 对镜自拍 街头抓拍 相机人像 室内自拍 定点三脚架",
    "主体": "一位成年女性 一位成年男性 一位中性风成年人 两位成年朋友 一对成年情侣",
    "人物气质": "清冷 松弛 甜酷 明艳 温柔 运动感 文艺 干练 俏皮",
    "身形": "纤细 修长 自然匀称 健美 丰满 娇小 高挑",
    "发型": "黑色直长发 自然微卷 短发齐耳 高马尾 低丸子头 齐肩发 侧分短发 蓬松卷发",
    "妆面": "素颜感 清透底妆 暖桃色妆 雾面红唇 冷淡裸妆 微光泽妆 烟熏眼妆",
    "表情": "直视镜头 侧目浅笑 垂眼沉思 自然大笑 轻抿嘴唇 望向画外 半笑回眸",
    "穿搭": "日常T恤牛仔 休闲衬衫 针织叠穿 简约连衣裙 运动休闲 通勤西装 街头工装 复古皮衣 晚宴礼服 泳装度假",
    "配饰": "细项链 耳钉 手表 叠戴戒指 太阳镜 棒球帽 斜挎包 丝巾",
    "姿势": "自然站立 靠墙侧身 边走边回头 坐姿微前倾 倚窗望外 蹲下系鞋带 回身整理外套 倚在栏杆上",
    "手部动作": "整理发丝 手持咖啡 单手插袋 双手自然垂放 扶眼镜 手搭椅背 拉外套衣领",
    "背景场景": "临街咖啡馆 便利店门口 公寓窗边 地铁站台 海边步道 老街巷口 酒店走廊 车内后排 城市天台 公园草地 空白摄影棚 夜市摊位",
    "时间天气": "晴朗上午 阴天午后 日落蓝调 夜晚 雨后 傍晚金色时段 室内无明确时段",
    "用光": "侧窗柔光 顶部漫射光 手机直闪 阴天散射光 逆光发丝 霓虹混合光 夕阳侧光 棚拍柔光箱",
    "色调": "中性自然 暖肤冷背景 奶油低对比 冷灰低饱和 暖色胶片 黑白纪实 鲜明高对比",
    "构图": "人物居中 三分法 偏心留白 前景遮挡 环境包围 镜面构图 对角线引导",
    "光学质感": "背景清晰可辨 柔和浅景深 广角近距离透视 长焦压缩空间 手机自然景深",
    "修图程度": "原相机轻修 清透精修 杂志级修饰 保留真实肌理 低清闪光快照",
    "生活细节": "风吹起碎发 衣料自然褶皱 面部细微色差 背景行人轻微拖影 玻璃自然反光 地面接触阴影",
}
CATALOG = {key: value.split() for key, value in CATEGORIES.items()}
STACK = {"配饰", "生活细节"}


class DapaoPortraitPhotoOptions:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "style": ("STRING", {"forceInput": True}),
            "request": ("STRING", {"forceInput": True}),
            "selection": ("STRING", {"default": "{}", "photo_catalog": CATALOG, "photo_stack": sorted(STACK)}),
            "count": ("INT", {"default": 0, "min": 0, "max": 12,
                              "tooltip": "0 = 按互斥选项最多的一栏自动分张。设为 1–12 可指定张数。"}),
        }, "optional": {"framing": ("STRING", {"forceInput": True})}}

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("逐张拍摄要求",)
    OUTPUT_IS_LIST = (True,)
    FUNCTION = "compose"
    CATEGORY = "大炮工具箱/人像摄影"

    def compose(self, style, request, selection, count, framing=""):
        choices = json.loads(selection)
        if not isinstance(choices, dict) or choices.keys() - CATALOG.keys():
            raise ValueError("拍摄选项格式错误，请重新选择。")
        active = {}
        for key, values in choices.items():
            if not isinstance(values, list) or any(v not in CATALOG[key] for v in values):
                raise ValueError(f"无法识别「{key}」选项，请重新选择。")
            if values:
                active[key] = list(dict.fromkeys(values))
        total = count or max((len(v) for k, v in active.items() if k not in STACK), default=1)
        prompts = []
        for i in range(total):
            selected = [f"{key}：{('、'.join(values) if key in STACK else values[i % len(values)])}"
                        for key, values in active.items()]
            prompts.append("\n".join([
                "摄影风格资料：", style, framing, "用户要求：", request.strip() or "自动构思真实人像。",
                f"本次拍摄第 {i + 1}/{total} 张，只写这张的单幅画面。",
                *selected, "未指定的栏目根据风格搭配；套图各张可变化抓拍瞬间。",
            ]))
        return (prompts,)



class DapaoPortraitFraming:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {}, "optional": {"image": ("IMAGE",)}}

    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("主图观察要求", "构图实测")
    FUNCTION = "measure"
    CATEGORY = "大炮工具箱/人像摄影"

    def measure(self, image=None):
        instruction = "主图定性。先读画面上下左右边界、底部裁切和双手实际位置，再记录造型与光线。"
        if image is None:
            return ("无主图，依照后续的用户文字安排拍摄。", "")

        import cv2
        import numpy as np

        gray_rgb = image[0, :, :, :3].detach()
        h, w = gray_rgb.shape[:2]
        ratio = min(1.0, 960 / max(h, w))
        width, height = max(1, round(w * ratio)), max(1, round(h * ratio))
        frame = (gray_rgb.cpu().numpy().clip(0, 1) * 255).astype(np.uint8)
        small = cv2.resize(frame, (width, height), interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY)
        detector = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
        if detector.empty():
            return (instruction, "")
        faces = detector.detectMultiScale(gray, 1.06, 6, minSize=(32, 32))
        if len(faces) != 1:
            return (instruction, "")

        x, y, fw, fh = faces[0]
        cx, cy = (x + fw / 2) / width, (y + fh / 2) / height
        side = "偏右" if cx > 0.58 else "偏左" if cx < 0.42 else "居中"
        measured = (f"主图构图实测（观看者方向）：面孔{side}，脸中心从画幅左边起约{cx:.0%}宽、"
                    f"从顶边起约{cy:.0%}高，脸框约占画幅宽度{fw / width:.0%}。"
                    "脸框不含帽子和头发。保留这种距离与位置，手动取景要求优先。")
        return (instruction + measured, measured)
