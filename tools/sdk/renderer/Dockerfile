FROM archlinux@sha256:41533ff3bb032b592d715e3b9cb77853bb2135778af096eb618cec6e80eac08c
RUN echo 'Server = https://archive.archlinux.org/repos/2026/12/20/$repo/os/$arch' > /etc/pacman.d/mirrorlist && \
    pacman -Syy --noconfirm fontforge python python-cairo python-pillow python-numpy && \
    pacman -Q | grep -Fx 'fontforge 20251009-6'
