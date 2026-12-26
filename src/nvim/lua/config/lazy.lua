-- ZNERTIA LazyVim manager setup. Installs lazy.nvim + LazyVim on first run;
-- the default plugin spec also enables ZNERTIA's theme-system colorscheme.
local lazypath = vim.fn.stdpath("data") .. "/lazy/lazy.nvim"
local lazyrepo = "https://github.com/folke/lazy.nvim.git"
local uv = vim.uv or vim.loop

-- A clone interrupted mid-checkout (network drop, closed terminal, or two
-- Neovim instances racing on first launch) can leave a directory that has
-- .git but no working tree. Checking for lazy's actual Lua module makes that
-- state self-healing instead of poisoning every later launch.
local function lazy_installed(path)
  return uv.fs_stat(path .. "/lua/lazy/init.lua") ~= nil
end

local function fail(message)
  vim.api.nvim_echo({
    { message, "ErrorMsg" },
    { "\nCheck your network connection and open Neovim again.\n", "WarningMsg" },
    { "\nPress any key to exit..." },
  }, true, {})
  vim.fn.getchar()
  os.exit(1)
end

local function install_lazy()
  local staging = lazypath .. ".tmp-" .. vim.fn.getpid()
  vim.fn.delete(staging, "rf")
  local out = vim.fn.system({
    "git",
    "clone",
    "--filter=blob:none",
    "--branch=stable",
    lazyrepo,
    staging,
  })
  if vim.v.shell_error ~= 0 or not lazy_installed(staging) then
    vim.fn.delete(staging, "rf")
    fail("Failed to clone lazy.nvim:\n" .. out)
  end
  if lazy_installed(lazypath) then
    -- Another Neovim instance finished installing it while we cloned.
    vim.fn.delete(staging, "rf")
    return
  end
  -- Drop a broken or partial previous install, then move the verified clone
  -- into place in one step so future launches can never see half a checkout.
  vim.fn.delete(lazypath, "rf")
  local ok, result = pcall(uv.fs_rename, staging, lazypath)
  if not ok or not result then
    vim.fn.delete(staging, "rf")
    if not lazy_installed(lazypath) then
      fail("Failed to install lazy.nvim: could not move the verified clone into place.")
    end
  end
end

if not lazy_installed(lazypath) then
  install_lazy()
end
vim.opt.rtp:prepend(lazypath)

require("lazy").setup({
  spec = {
    -- add LazyVim and import its plugins
    { "LazyVim/LazyVim", import = "lazyvim.plugins" },
    -- import/override with your plugins
    { import = "plugins" },
  },
  defaults = {
    -- By default, only LazyVim plugins will be lazy-loaded. Your custom plugins will load during startup.
    -- If you know what you're doing, you can set this to `true` to have all your custom plugins lazy-loaded by default.
    lazy = false,
    -- It's recommended to leave version=false for now, since a lot the plugin that support versioning,
    -- have outdated releases, which may break your Neovim install.
    version = false, -- always use the latest git commit
    -- version = "*", -- try installing the latest stable version for plugins that support semver
  },
  install = { colorscheme = { "tokyonight", "habamax" } },
  checker = {
    enabled = true, -- check for plugin updates periodically
    notify = false, -- notify on update
  }, -- automatically check for plugin updates
  performance = {
    rtp = {
      -- disable some rtp plugins
      disabled_plugins = {
        "gzip",
        -- "matchit",
        -- "matchparen",
        -- "netrwPlugin",
        "tarPlugin",
        "tohtml",
        "tutor",
        "zipPlugin",
      },
    },
  },
})
