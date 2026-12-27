# 导入节点
from .image_switch_node import ImageMultiSwitchNode
from .image_layout_node import ImageLayoutNode
from .make_image_batch_node import MakeImageBatchNode
from .image_aspect_ratio_node import ImageAspectRatioResizeNode
from .image_pad_direction_node import DapaoImagePadDirectionNode
from .prompt_brake_node import PromptBrakeNode
from .realtime_image_adjust_node import DapaoRealtimeImageAdjustNode
from .image_grid_stitcher_v2_node import ImageGridStitcherV2Node
from .dapao_batch_image_grid_node import DapaoBatchImageGrid
from .dapao_load_folder_images_node import DapaoLoadFolderImages
from .dapao_safe_save_image_node import DapaoSafeSaveImage
from .dapao_save_psd_node import DapaoSavePSD
from .dapao_image_ratio_limit_node import DapaoImageRatioLimitNode
from .dapao_batch_image_resize_node import DapaoBatchImageResize
from .dapao_image_compression_node import DapaoImageCompressionNode
from .dapao_random_prompt_line_extract_node import DapaoRandomPromptLineExtractNode
from .dapao_random_prompt_line_combine_node import DapaoRandomPromptLineCombineNode
from .dapao_prompt_line_repeat_node import DapaoPromptLineRepeatNode
from .dapao_smart_memory_optimizer_node import DapaoSmartMemoryOptimizerNode
from .dapao_image_color_box_node import DapaoImageColorBoxNode
from .dapao_image_split_node import DapaoImageSplitNode
from .dapao_image_unpack_node import DapaoImageUnpackNode
from .dapao_image_watermark_node import DapaoImageWatermarkNode

# 前端资源目录
WEB_DIRECTORY = "./web"

# 节点注册配置
NODE_CLASS_MAPPINGS = {
    "DapaoImageMultiSwitchNode": ImageMultiSwitchNode,      # 多图片开关节点
    "DapaoImageLayoutNode": ImageLayoutNode,                # 图片排列节点
    "DapaoMakeImageBatchNode": MakeImageBatchNode,          # 制作图像批次节点
    "DapaoImageAspectRatioResizeNode": ImageAspectRatioResizeNode, # 按宽高比缩放节点
    "DapaoImagePadDirectionNode": DapaoImagePadDirectionNode, # 按方向外补画板
    "DapaoPromptBrakeNode": PromptBrakeNode,                # 提示词刹车节点
    "DapaoRealtimeImageAdjustNode": DapaoRealtimeImageAdjustNode,     # 实时图像调整节点
    "DapaoImageGridStitcherV2Node": ImageGridStitcherV2Node,          # 图片网格拼接 V2
    "DapaoBatchImageGrid": DapaoBatchImageGrid,                       # 🐭批次图组合
    "DapaoLoadFolderImages": DapaoLoadFolderImages,                   # 🦁文件夹加载图像
    "DapaoSafeSaveImage": DapaoSafeSaveImage,                         # 😶‍🌫️安全保存图像
    "DapaoSavePSD": DapaoSavePSD,                                     # 🐋保存为PSD
    "DapaoImageRatioLimitNode": DapaoImageRatioLimitNode,             # 🫎图像比尺寸限定
    "DapaoBatchImageResize": DapaoBatchImageResize,                   # 🐣批量文件尺寸修改
    "DapaoImageCompressionNode": DapaoImageCompressionNode,           # 🦖画质无损压缩
    "DapaoRandomPromptLineExtractNode": DapaoRandomPromptLineExtractNode,
    "DapaoRandomPromptLineCombineNode": DapaoRandomPromptLineCombineNode,
    "DapaoPromptLineRepeatNode": DapaoPromptLineRepeatNode,
    "DapaoSmartMemoryOptimizerNode": DapaoSmartMemoryOptimizerNode,
    "DapaoImageColorBoxNode": DapaoImageColorBoxNode,               # 🐭图像分色框选
    "DapaoImageSplitNode": DapaoImageSplitNode,                     # 🐅图像分割
    "DapaoImageUnpackNode": DapaoImageUnpackNode,                   # 🐬图像拆分
    "DapaoImageWatermarkNode": DapaoImageWatermarkNode,             # 🐥图像水印
}

# 节点显示名称映射
NODE_DISPLAY_NAME_MAPPINGS = {
    "DapaoImageMultiSwitchNode": "多图片开关节点 🔢@炮老师的小课堂",
    "DapaoImageLayoutNode": "图片排列节点 📐@炮老师的小课堂",
    "DapaoMakeImageBatchNode": "制作图像批次 📦@炮老师的小课堂",
    "DapaoImageAspectRatioResizeNode": "按宽高比缩放 📐@炮老师的小课堂",
    "DapaoImagePadDirectionNode": "按方向外补画板 🖌️@炮老师的小课堂",
    "DapaoPromptBrakeNode": "🦭提示词刹车@炮老师的小课堂",
    "DapaoRealtimeImageAdjustNode": "实时图像调整 🎨@炮老师的小课堂",
    "DapaoImageGridStitcherV2Node": "图片网格拼接 🧩@炮老师的小课堂",
    "DapaoBatchImageGrid": "🐭批次图组合@炮老师的小课堂",
    "DapaoLoadFolderImages": "🦁文件夹加载图像@炮老师的小课堂",
    "DapaoSafeSaveImage": "😶‍🌫️安全保存图像@炮老师的小课堂",
    "DapaoSavePSD": "🐋保存为PSD@炮老师的小课堂",
    "DapaoImageRatioLimitNode": "🫎图像尺寸与比例限定@炮老师的小课堂",
    "DapaoBatchImageResize": "🐣批量文件尺寸修改@炮老师的小课堂",
    "DapaoImageCompressionNode": "🦖画质无损压缩@炮老师的小课堂",
    "DapaoRandomPromptLineExtractNode": "🐧随机提示词行提取@炮老师的小课堂",
    "DapaoRandomPromptLineCombineNode": "🐧随机提示词行组合@炮老师的小课堂",
    "DapaoPromptLineRepeatNode": "🐧提示词行复制@炮老师的小课堂",
    "DapaoSmartMemoryOptimizerNode": "🐙显存丨内存智能优化@炮老师的小课堂",
    "DapaoImageColorBoxNode": "🐭图像分色框选@炮老师的小课堂",
    "DapaoImageSplitNode": "🐅图像分割@炮老师的小课堂",
    "DapaoImageUnpackNode": "🐬图像拆分@炮老师的小课堂",
    "DapaoImageWatermarkNode": "🐥图像水印@炮老师的小课堂",
}

# 导出所有节点
__all__ = ['NODE_CLASS_MAPPINGS', 'NODE_DISPLAY_NAME_MAPPINGS', 'WEB_DIRECTORY']

from .dapao_face_swap_region import DapaoFaceSwapRegion
NODE_CLASS_MAPPINGS["DapaoFaceSwapRegion"] = DapaoFaceSwapRegion
NODE_DISPLAY_NAME_MAPPINGS["DapaoFaceSwapRegion"] = "🎭 局部换脸设置@炮老师小课堂"

from .dapao_face_harmonize import DapaoFaceHarmonize
NODE_CLASS_MAPPINGS["DapaoFaceHarmonize"] = DapaoFaceHarmonize
NODE_DISPLAY_NAME_MAPPINGS["DapaoFaceHarmonize"] = "换脸肤色、光影与朝向融合"

from . import dapao_outfit_regions
NODE_CLASS_MAPPINGS.update(dapao_outfit_regions.NODE_CLASS_MAPPINGS)
NODE_DISPLAY_NAME_MAPPINGS.update(dapao_outfit_regions.NODE_DISPLAY_NAME_MAPPINGS)

from .dapao_hem_guide import DapaoHemGuide
NODE_CLASS_MAPPINGS["DapaoHemGuide"] = DapaoHemGuide
NODE_DISPLAY_NAME_MAPPINGS["DapaoHemGuide"] = "👖 下摆版型与轮廓预览@炮老师小课堂"

from .dapao_outfit_pose_contract import DapaoOutfitPoseContract
NODE_CLASS_MAPPINGS["DapaoOutfitPoseContract"] = DapaoOutfitPoseContract
NODE_DISPLAY_NAME_MAPPINGS["DapaoOutfitPoseContract"] = "姿势取景约束 · 双向近景优先"

from . import manga_project
NODE_CLASS_MAPPINGS.update(manga_project.NODE_CLASS_MAPPINGS)
NODE_DISPLAY_NAME_MAPPINGS.update(manga_project.NODE_DISPLAY_NAME_MAPPINGS)

from .dapao_video_compare import DapaoVideoCompare
NODE_CLASS_MAPPINGS["DapaoVideoCompare"] = DapaoVideoCompare
NODE_DISPLAY_NAME_MAPPINGS["DapaoVideoCompare"] = "🎞️ 视频对比@炮老师小课堂"
from . import dapao_video_compare_export

from .portrait_photo_options import DapaoPortraitFraming, DapaoPortraitPhotoOptions
NODE_CLASS_MAPPINGS["DapaoPortraitPhotoOptions"] = DapaoPortraitPhotoOptions
NODE_DISPLAY_NAME_MAPPINGS["DapaoPortraitPhotoOptions"] = "📷 人像拍摄多选@炮老师小课堂"

NODE_CLASS_MAPPINGS["DapaoPortraitFraming"] = DapaoPortraitFraming
NODE_DISPLAY_NAME_MAPPINGS["DapaoPortraitFraming"] = "主图人脸位置与占比"

from .dapao_video_edit_settings import DapaoVideoEditSettings
NODE_CLASS_MAPPINGS["DapaoVideoEditSettings"] = DapaoVideoEditSettings
NODE_DISPLAY_NAME_MAPPINGS["DapaoVideoEditSettings"] = "视频选区与输出设置@炮老师小课堂"
from .dapao_segment_plan import DapaoSegmentWindow
NODE_CLASS_MAPPINGS["DapaoSegmentWindow"] = DapaoSegmentWindow
NODE_DISPLAY_NAME_MAPPINGS["DapaoSegmentWindow"] = "读取当前分段范围@炮老师小课堂"
from .dapao_segment_plan import DapaoShotOverview, DapaoReviewedPlan
NODE_CLASS_MAPPINGS.update(DapaoShotOverview=DapaoShotOverview,DapaoReviewedPlan=DapaoReviewedPlan)
NODE_DISPLAY_NAME_MAPPINGS.update(DapaoShotOverview="原片时间联系表",DapaoReviewedPlan="智能切点复核与执行计划")

from .dapao_product_references import DapaoProductReferences
NODE_CLASS_MAPPINGS["DapaoProductReferences"] = DapaoProductReferences
NODE_DISPLAY_NAME_MAPPINGS["DapaoProductReferences"] = "电商产品视图与参考分配@炮老师的小课堂"

from .dapao_ad_sound import DapaoAdCopy, DapaoAdMix
NODE_CLASS_MAPPINGS.update(DapaoAdCopy=DapaoAdCopy,DapaoAdMix=DapaoAdMix)
NODE_DISPLAY_NAME_MAPPINGS.update(DapaoAdCopy="电商广告台词分离@炮老师的小课堂",DapaoAdMix="电商广告混音@炮老师的小课堂")

from .dapao_product_references import DapaoAdGuideFade
NODE_CLASS_MAPPINGS["DapaoAdGuideFade"] = DapaoAdGuideFade
NODE_DISPLAY_NAME_MAPPINGS["DapaoAdGuideFade"] = "电商白模独立衰减@炮老师的小课堂"

from .dapao_ad_intent import DapaoAdIntent
NODE_CLASS_MAPPINGS["DapaoAdIntent"] = DapaoAdIntent
NODE_DISPLAY_NAME_MAPPINGS["DapaoAdIntent"] = "电商需求识别与精准锁定@炮老师的小课堂"

from .dapao_ad_sound import DapaoAdSoundOptions, DapaoAdVoiceDirector, DapaoAdAdaptiveMix
NODE_CLASS_MAPPINGS.update(DapaoAdSoundOptions=DapaoAdSoundOptions,DapaoAdVoiceDirector=DapaoAdVoiceDirector,DapaoAdAdaptiveMix=DapaoAdAdaptiveMix)
NODE_DISPLAY_NAME_MAPPINGS.update(DapaoAdSoundOptions="电商声音偏好@炮老师的小课堂",DapaoAdVoiceDirector="电商声画调度@炮老师的小课堂",DapaoAdAdaptiveMix="电商智能混音@炮老师的小课堂")

from .dapao_k6_video import DapaoK6VideoUpscale
NODE_CLASS_MAPPINGS["DapaoK6VideoUpscale"] = DapaoK6VideoUpscale
NODE_DISPLAY_NAME_MAPPINGS["DapaoK6VideoUpscale"] = "大炮 Kandinsky 6 成片放大"

from .dapao_tela_h3 import DapaoTelaControl, DapaoTelaInputs, DapaoTelaReferences, DapaoTelaSlotSwitches
NODE_CLASS_MAPPINGS["DapaoTelaSlotSwitches"] = DapaoTelaSlotSwitches
NODE_DISPLAY_NAME_MAPPINGS["DapaoTelaSlotSwitches"] = "Tela H3 · 参考素材开关"
NODE_CLASS_MAPPINGS.update(DapaoTelaControl=DapaoTelaControl, DapaoTelaInputs=DapaoTelaInputs,
                           DapaoTelaReferences=DapaoTelaReferences)
NODE_DISPLAY_NAME_MAPPINGS.update(DapaoTelaControl="Tela H3 · 生成模式与素材",
                                  DapaoTelaInputs="Tela H3 · 素材分配",
                                  DapaoTelaReferences="Tela H3 · 多模态参考")

from . import dapao_tela_sampler
NODE_CLASS_MAPPINGS.update(dapao_tela_sampler.NODE_CLASS_MAPPINGS)
NODE_DISPLAY_NAME_MAPPINGS.update(dapao_tela_sampler.NODE_DISPLAY_NAME_MAPPINGS)

from . import dapao_h3_studio
NODE_CLASS_MAPPINGS.update(dapao_h3_studio.NODE_CLASS_MAPPINGS)
NODE_DISPLAY_NAME_MAPPINGS.update(dapao_h3_studio.NODE_DISPLAY_NAME_MAPPINGS)

from . import dapao_white_previs_clip
NODE_CLASS_MAPPINGS.update(dapao_white_previs_clip.NODE_CLASS_MAPPINGS)
NODE_DISPLAY_NAME_MAPPINGS.update(dapao_white_previs_clip.NODE_DISPLAY_NAME_MAPPINGS)

from . import dapao_video_timeline
NODE_CLASS_MAPPINGS.update(dapao_video_timeline.NODE_CLASS_MAPPINGS)
NODE_DISPLAY_NAME_MAPPINGS.update(dapao_video_timeline.NODE_DISPLAY_NAME_MAPPINGS)

from . import dapao_white_studio
NODE_CLASS_MAPPINGS.update(dapao_white_studio.NODE_CLASS_MAPPINGS)
NODE_DISPLAY_NAME_MAPPINGS.update(dapao_white_studio.NODE_DISPLAY_NAME_MAPPINGS)
