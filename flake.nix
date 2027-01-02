{
  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixpkgs-unstable";
  inputs.blood.url = "github:davidpdrsn/blood-flake";
  inputs.blood.inputs.nixpkgs.follows = "nixpkgs";

  outputs =
    { nixpkgs, blood, ... }:
    let
      inherit (nixpkgs) lib;
      systems = [
        "aarch64-darwin"
        "x86_64-linux"
        "aarch64-linux"
      ];
      armLinuxBlood =
        let
          pkgs = nixpkgs.legacyPackages.aarch64-linux;
          version = blood.packages.x86_64-linux.default.version;
          archive = pkgs.fetchurl {
            url = "https://github.com/anomalyco/blood/releases/download/v${version}/blood-${version}-linux-arm64.tar.gz";
            sha256 = "db755c912a1de54152ba1cb7bebcc0cf7266356416df4f29e650df3bae96a387";
          };
        in
        pkgs.runCommand "blood-${version}" { dontFixup = true; } ''
          mkdir -p "$out/lib/blood" "$out/bin"
          tar -xzf ${archive} -C "$out/lib/blood"
          ln -s ../lib/blood/blood ../lib/blood/blood-dev "$out/bin/"
        '';
    in
    {
      devShells = lib.genAttrs systems (
        system:
        let
          pkgs = nixpkgs.legacyPackages.${system};
          linux = pkgs.stdenv.hostPlatform.isLinux;
          openssl = pkgs.openssl.override { static = true; };
        in
        {
          default = pkgs.mkShellNoCC {
            packages = [
              (if system == "aarch64-linux" then armLinuxBlood else blood.packages.${system}.default)
              pkgs.go
              pkgs.python3
              pkgs.ffmpeg.bin
              pkgs.openssl.bin
            ]
            ++ lib.optional linux pkgs.lld;
            shellHook = ''
              unset BLOOD_TOOLCHAIN BLOOD_STD_STORE
              export HAKUDO_OPENSSL=${openssl.out}
              export HAKUDO_OPENSSL_DEV=${openssl.dev}
            ''
            + lib.optionalString linux ''
              export BLOOD_CC=/usr/bin/clang
              export BLOOD_MUSL_SYSROOT=${pkgs.musl}
              export HAKUDO_MUSL_DEV=${pkgs.musl.dev}
              export HAKUDO_MUSL_OPENSSL=${pkgs.pkgsStatic.openssl.out}
              export HAKUDO_MUSL_OPENSSL_DEV=${pkgs.pkgsStatic.openssl.dev}
            '';
          };
        }
      );
    };
}
