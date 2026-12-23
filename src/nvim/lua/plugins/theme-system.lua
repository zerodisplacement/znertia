-- Keep Neovim on the active ZNERTIA theme-system palette.
--
-- The generated colorscheme lives at ~/.config/nvim/colors/theme-system.lua
-- (a symlink managed by theme-engine.py). LazyVim loads it by default, and a
-- lightweight timer re-applies it whenever the theme engine regenerates the
-- file, so already-running Neovim instances follow Nord/Everforest switches.
-- A user editing ~/.config/nvim/lua/plugins/theme-system.lua can change this
-- behaviour because the file is user-owned configuration, seeded only once.

local theme_file = vim.fn.stdpath("config") .. "/colors/theme-system.lua"
local uv = vim.uv or vim.loop

local function start_sync()
  local existing = _G.znertia_theme_sync_timer
  if existing then
    pcall(function()
      existing:stop()
      existing:close()
    end)
  end

  local last_mtime = vim.fn.getftime(theme_file)
  local timer = uv and uv.new_timer()
  if not timer then
    return
  end
  -- Keep the libuv handle anchored in Lua while the timer is active.
  -- (libuv userdata cannot be stored in Vimscript globals via vim.g.)
  _G.znertia_theme_sync_timer = timer
  timer:start(1000, 1000, function()
    local mtime = vim.fn.getftime(theme_file)
    if mtime == last_mtime then
      return
    end
    last_mtime = mtime
    vim.schedule(function()
      if vim.fn.filereadable(theme_file) == 1 then
        pcall(vim.cmd.colorscheme, "theme-system")
        pcall(vim.cmd, "redrawstatus")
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
      -- Keep first launch calm; users can still open :LazyVim news manually.
      news = { lazyvim = false, neovim = false },
    },
  },
}
