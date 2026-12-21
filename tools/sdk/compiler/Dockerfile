FROM fedora@sha256:a7d72ba2745b100a3351087472e5ee7b2450af7cf331e7673007e3817612839c
# The frozen release repository excludes rolling compiler updates.
RUN dnf install -y --repo=fedora --setopt=install_weak_deps=False gcc glibc-static nasm make cmake \
    pkgconf-pkg-config autoconf automake libtool ucrt64-gcc ucrt64-winpthreads-static wine-core wine-cms wine-common \
    tar gzip diffutils patch perl python3 findutils which && dnf clean all
