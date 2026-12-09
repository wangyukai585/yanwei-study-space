-- pandoc 过滤器：导出 Word 时统一设置图片宽度，避免大图超出页面。
function Image(img)
  local width = "14.5cm"
  if img.src:find("个人中心") or img.src:find("状态图") then width = "12cm" end
  if img.src:find("手机端") then width = "6cm" end
  img.attributes.width = width
  return img
end
