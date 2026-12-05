import math

import torch
import numpy as np
from PIL import Image, ImageDraw, ImageFont


SIZE_MODE_AUTO = "自动（首图优先，无图用预设）"
SIZE_MODE_PRESET = "预设比例（百万像素）"
SIZE_MODE_CUSTOM = "自定义宽高"


class DapaoImageRatioLimitNode:
    """
    图像比尺寸限定节点
    """
    
    @classmethod
    def INPUT_TYPES(cls):
        # 生成 0.1 到 5.0 的百万像素选项，步长 0.1
        megapixel_options = [f"{i/10:.1f}" for i in range(1, 51)]
        
        return {
            "required": {
                "🧭 尺寸模式": ([
                    SIZE_MODE_AUTO,
                    SIZE_MODE_PRESET,
                    SIZE_MODE_CUSTOM,
                ], {"default": SIZE_MODE_AUTO, "tooltip": "自动：接图时按首图比例，未接图或空图时回退到预设比例。"}),
                "📏 上游最长边": ("INT", {"default": 2048, "min": 256, "max": 8192, "step": 64, "tooltip": "自动模式接图时，输出图像最长边的目标像素。"}),
                "🔢 百万像素": (megapixel_options, {"default": "1.0", "tooltip": "目标图像的总像素数（百万级）"}),
                "📐 宽高比": ([
                    "1:1 (正方形)",
                    "2:3 (经典竖屏)", "3:4 (黄金比例竖)", "3:5 (优雅竖屏)", "4:5 (艺术画框竖)", "5:7 (标准竖屏)", "5:8 (高耸竖屏)",
                    "7:9 (现代竖屏)", "9:16 (手机竖屏)", "9:19 (高瘦竖屏)", "9:21 (超高竖屏)", "9:32 (摩天大楼)",
                    "3:2 (经典横屏)", "4:3 (黄金比例横)", "5:3 (宽视野)", "5:4 (平衡画框横)", "7:5 (优雅横屏)", "8:5 (电影视角)",
                    "9:7 (艺术横屏)", "16:9 (电脑屏幕)", "19:9 (电影超宽)", "21:9 (史诗超宽)", "32:9 (极限超宽)"
                ], {"default": "1:1 (正方形)", "tooltip": "预设的宽高比"}),
                "🔢 整除倍数": (["8", "16", "32", "64"], {"default": "64", "tooltip": "宽高数值必须能被此数整除"}),
                "🔘 启用自定义比例": ("BOOLEAN", {"default": False, "label_on": "启用", "label_off": "禁用", "tooltip": "是否使用下方自定义宽高比"}),
                "↔️ 自定义宽度": ("INT", {"default": 1024, "min": 64, "max": 8192, "step": 8, "tooltip": "尺寸模式为“自定义宽高”时使用。"}),
                "↕️ 自定义高度": ("INT", {"default": 1024, "min": 64, "max": 8192, "step": 8, "tooltip": "尺寸模式为“自定义宽高”时使用。"}),
            },
            "optional": {
                "🖼️ 上游图像": ("IMAGE", {"tooltip": "自动模式读取第一张图；未连接或空图时自动回退预设比例。"}),
                "✏️ 自定义宽高比": ("STRING", {"default": "1:1", "tooltip": "格式如 16:9"}),
            }
        }

    RETURN_TYPES = ("INT", "INT", "STRING", "IMAGE")
    RETURN_NAMES = ("↔️ 宽度", "↕️ 高度", "📝 分辨率信息", "🖼️ 预览图")
    FUNCTION = "calculate_dimensions"
    CATEGORY = "🤖Dapao-Toolbox"
    OUTPUT_NODE = False

    def create_preview_image(self, width, height, resolution, ratio_display):
        # 1024x1024 预览画布
        preview_size = (1024, 1024)
        image = Image.new('RGB', preview_size, (0, 0, 0))  # 黑色背景
        draw = ImageDraw.Draw(image)

        # 绘制深灰色网格
        grid_color = '#333333'
        grid_spacing = 50
        for x in range(0, preview_size[0], grid_spacing):
            draw.line([(x, 0), (x, preview_size[1])], fill=grid_color)
        for y in range(0, preview_size[1], grid_spacing):
            draw.line([(0, y), (preview_size[0], y)], fill=grid_color)

        # 计算预览框尺寸（最大800像素）
        preview_width = 800
        preview_height = int(preview_width * (height / width))
        
        # 如果高度过高，则以高度为基准
        if preview_height > 800:
            preview_height = 800
            preview_width = int(preview_height * (width / height))

        # 计算居中位置
        x_offset = (preview_size[0] - preview_width) // 2
        y_offset = (preview_size[1] - preview_height) // 2

        # 绘制红框
        draw.rectangle(
            [(x_offset, y_offset), (x_offset + preview_width, y_offset + preview_height)],
            outline='red',
            width=4
        )

        # 绘制文本
        try:
            # 计算文本位置
            text_y = y_offset + preview_height // 2
            
            # 分辨率文本 (红色)
            font_size_large = 48
            font_size_medium = 36
            font_size_small = 32
            
            # 尝试加载默认字体，如果失败则使用默认字体对象
            try:
                font_large = ImageFont.truetype("arial.ttf", font_size_large)
                font_medium = ImageFont.truetype("arial.ttf", font_size_medium)
                font_small = ImageFont.truetype("arial.ttf", font_size_small)
            except:
                font_large = ImageFont.load_default()
                font_medium = ImageFont.load_default()
                font_small = ImageFont.load_default()

            draw.text((preview_size[0]//2, text_y), 
                     f"{width}x{height}", 
                     fill='red', 
                     anchor="mm",
                     font=font_large)
            
            # 比例文本 (红色)
            draw.text((preview_size[0]//2, text_y + 60),
                     f"({ratio_display})",
                     fill='red',
                     anchor="mm",
                     font=font_medium)
            
            # 底部信息文本 (白色)
            draw.text((preview_size[0]//2, y_offset + preview_height + 60),
                     f"Resolution: {resolution}",
                     fill='white',
                     anchor="mm",
                     font=font_small)
            
        except Exception as e:
            print(f"DapaoImageRatioLimitNode: Error drawing text - {e}")

        # 转换为 Tensor
        return self.pil2tensor(image)

    def _round_to_multiple(self, value, divisible_by):
        return max(divisible_by, int(round(value / divisible_by)) * divisible_by)

    def _fit_ratio_to_longest_edge(self, width_ratio, height_ratio, longest_edge, divisible_by):
        longest_edge = max(divisible_by, int(longest_edge // divisible_by) * divisible_by)
        if width_ratio >= height_ratio:
            width = longest_edge
            height = self._round_to_multiple(
                longest_edge * height_ratio / width_ratio,
                divisible_by,
            )
        else:
            height = longest_edge
            width = self._round_to_multiple(
                longest_edge * width_ratio / height_ratio,
                divisible_by,
            )
        return width, height

    def _parse_ratio(self, ratio_text):
        try:
            width_ratio, height_ratio = map(float, ratio_text.split(":", 1))
            if width_ratio > 0 and height_ratio > 0:
                return width_ratio, height_ratio
        except (TypeError, ValueError):
            pass
        print(f"DapaoImageRatioLimitNode: Invalid ratio format '{ratio_text}', using 1:1")
        return 1.0, 1.0

    def _first_image_dimensions(self, image):
        if image is None or not hasattr(image, "shape"):
            return None
        shape = image.shape
        if len(shape) == 4:
            if shape[0] < 1:
                return None
            height, width = int(shape[1]), int(shape[2])
        elif len(shape) == 3:
            height, width = int(shape[0]), int(shape[1])
        else:
            return None
        if width < 1 or height < 1:
            return None
        return width, height

    def _preset_dimensions(self, megapixel, aspect_ratio_str, divisible_by, use_custom, custom_ratio_str):
        if use_custom and custom_ratio_str:
            numeric_ratio = custom_ratio_str
            ratio_display = custom_ratio_str
        else:
            numeric_ratio = aspect_ratio_str.split(" ")[0]
            ratio_display = numeric_ratio

        width_ratio, height_ratio = self._parse_ratio(numeric_ratio)
        total_pixels = megapixel * 1_000_000
        base = math.sqrt(total_pixels / (width_ratio * height_ratio))
        width = self._round_to_multiple(base * width_ratio, divisible_by)
        height = self._round_to_multiple(base * height_ratio, divisible_by)
        return width, height, ratio_display, "预设比例"

    def calculate_dimensions(self, **kwargs):
        size_mode = kwargs.get("🧭 尺寸模式", SIZE_MODE_AUTO)
        longest_edge = int(kwargs.get("📏 上游最长边", 2048))
        megapixel = float(kwargs.get("🔢 百万像素", "1.0"))
        aspect_ratio_str = kwargs.get("📐 宽高比", "1:1 (正方形)")
        divisible_by = int(kwargs.get("🔢 整除倍数", "64"))
        use_custom_ratio = kwargs.get("🔘 启用自定义比例", False)
        custom_ratio_str = kwargs.get("✏️ 自定义宽高比", "1:1")
        custom_width = int(kwargs.get("↔️ 自定义宽度", 1024))
        custom_height = int(kwargs.get("↕️ 自定义高度", 1024))
        upstream_image = kwargs.get("🖼️ 上游图像")

        image_size = self._first_image_dimensions(upstream_image)
        if size_mode == SIZE_MODE_CUSTOM:
            width = self._round_to_multiple(custom_width, divisible_by)
            height = self._round_to_multiple(custom_height, divisible_by)
            gcd = math.gcd(width, height)
            ratio_display = f"{width // gcd}:{height // gcd}"
            source_label = "自定义宽高"
        elif size_mode == SIZE_MODE_AUTO and image_size is not None:
            source_width, source_height = image_size
            width, height = self._fit_ratio_to_longest_edge(
                source_width,
                source_height,
                longest_edge,
                divisible_by,
            )
            gcd = math.gcd(width, height)
            ratio_display = f"{width // gcd}:{height // gcd}"
            source_label = f"上游首图 {source_width}x{source_height}"
        else:
            width, height, ratio_display, source_label = self._preset_dimensions(
                megapixel,
                aspect_ratio_str,
                divisible_by,
                use_custom_ratio,
                custom_ratio_str,
            )
            if size_mode == SIZE_MODE_AUTO:
                source_label = "无有效上游图，自动回退预设"

        resolution = f"{width} x {height} | {source_label}"
        preview = self.create_preview_image(width, height, resolution, ratio_display)
        return (width, height, resolution, preview)

    def pil2tensor(self, image):
        return torch.from_numpy(np.array(image).astype(np.float32) / 255.0).unsqueeze(0)
