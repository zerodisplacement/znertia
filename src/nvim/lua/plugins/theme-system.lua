-- Keep Neovim on the same theme-system palette as the rest of the desktop.
-- The generated colorscheme lives in ~/.config/nvim/colors/theme-system.lua
-- (a symlink managed by theme-engine.py). A timer re-applies it whenever the
-- active theme changes, so running Neovim instances follow Nord/Everforest.

local theme_file = vim.fn.stdpath("config") .. "/colors/theme-system.lua"
local uv = vim.uv or vim.loop

local function start_sync()
  local last_mtime = vim.fn.getftime(theme_file)
  local timer = uv and uv.new_timer()
  if not timer then
    return
  end
  timer:start(1000, 1000, function()
    local mtime = vim.fn.getftime(theme_file)
    if mtime == last_mtime then
      return
    end
    last_mtime = mtime
    vim.schedule(function()
      if vim.fn.filereadable(theme_file) == 1 then
        vim.cmd.colorscheme("theme-system")
        vim.cmd("redrawstatus")
      end
    end)
  end)
end

return {
  {
    "LazyVim/LazyVim",
    init = start_sync,
    opts = {
      colorscheme = "theme-system",
    },
  },
}
