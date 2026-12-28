-- Options are automatically loaded before lazy.nvim startup
-- Default options that are always set: https://github.com/LazyVim/LazyVim/blob/main/lua/lazyvim/config/options.lua
-- Add any additional options here

vim.g.mapleader = " "
vim.g.maplocalleader = "\\"

-- Keep line numbers in normal sequential order (1, 2, 3, ...).
-- LazyVim enables relative numbers by default, which makes the gutter count
-- distance from the cursor instead of showing each line's real number.
vim.opt.number = true
vim.opt.relativenumber = false

local function enforce_absolute_line_numbers()
  vim.wo.number = true
  vim.wo.relativenumber = false
end

vim.api.nvim_create_autocmd({ "WinEnter", "BufWinEnter", "FileType" }, {
  callback = enforce_absolute_line_numbers,
})
