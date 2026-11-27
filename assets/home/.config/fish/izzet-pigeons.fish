fish_add_path --global ~/.local/bin ~/.local/share/fresh-editor
set -gx EDITOR fresh
set -gx VISUAL fresh

if status is-interactive
    function fish_greeting
    end
    set -g fish_color_command 64ACFF
    set -g fish_color_param E2EAF6
    set -g fish_color_autosuggestion A4B3CA
    set -g fish_color_error FF6973
    set -g fish_color_quote A1DDB6
    set -g fish_color_operator C5B9FF
    set -gx STARSHIP_CONFIG ~/.config/fish/izzet-pigeons.toml
    starship init fish | source
    zoxide init fish | source
end
