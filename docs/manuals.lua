-- Adapt the Markdown books to standalone Word documents and their PDF copies.
-- Keep local chapter links and make repository references usable outside the checkout.
local repository = "https://github.com/muman613/venice.ai-tools/blob/main/"

function Link(link)
  local target = link.target
  if target:match("^%.%./") then
    link.target = repository .. target:sub(4)
  elseif not target:match("^#") and not target:match("^%a[%w+.-]*:") then
    link.target = repository .. "docs/" .. target
  end
  return link
end

function Image(image)
  -- Fit the screenshots inside the text area, including tall dialogs.
  local _, bytes = pandoc.mediabag.fetch(image.src)
  if not bytes or bytes:sub(1, 8) ~= "\137PNG\r\n\26\n" then
    error("Expected a PNG illustration at " .. image.src)
  end
  local width, height = string.unpack(">I4I4", bytes, 17)
  local scale = math.min(6.7 / width, 5.3 / height)
  image.attributes.width = string.format("%.2fin", width * scale)
  image.attributes.height = string.format("%.2fin", height * scale)
  return image
end

function Header(header)
  -- Pandoc already prints the metadata title on the cover.
  if header.level == 1 then
    return {}
  end
  if header.level == 2 then
    header.level = 1
  elseif header.level == 3 then
    header.level = 2
  end
  return header
end

function Table(table)
  -- Give API names room to fit on one line in the three-column module finder.
  local header = pandoc.utils.stringify(table.head or table.headers)
  local widths = header:match("Chapter") and {0.30, 0.55, 0.15} or {0.22, 0.35, 0.43}
  if table.colspecs and #table.colspecs == 3 then
    for index, width in ipairs(widths) do
      table.colspecs[index][2] = width
    end
  elseif table.widths and #table.widths == 3 then
    table.widths = widths
  end
  return table
end

function CodeBlock(block)
  -- The architecture diagram uses simple Mermaid edges with optional node labels.
  if block.classes[1] == "mermaid" then
    local labels = {}
    for name, label in block.text:gmatch('(%w+)%["([^"]+)"%]') do
      labels[name] = label
    end
    local edges = {}
    for line in block.text:gmatch("[^\n]+") do
      local caller, dependency = line:gsub('%["[^"]+"%]', ""):match("(%w+) %-%-> (%w+)")
      if caller then
        edges[#edges + 1] = (labels[caller] or caller) .. " → " .. (labels[dependency] or dependency)
      end
    end
    return pandoc.CodeBlock(table.concat(edges, "\n"))
  end
end
