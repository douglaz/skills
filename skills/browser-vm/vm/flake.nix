{
  description = "Isolated NixOS QEMU VM that runs Chromium for browser automation over CDP";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
  # The default CAPTCHA extension, pinned by flake.lock. It is fetched over SSH from a private
  # repository, and only when the VM loads it: with BROWSER_VM_EXTENSION=nopecha it is never fetched.
  inputs.captcha-assist = {
    url = "git+ssh://git@github.com/douglaz/clean-captcha-ext?ref=master";
    flake = false;
  };

  outputs =
    { self, nixpkgs, captcha-assist }:
    let
      system = "x86_64-linux";
    in
    {
      nixosConfigurations.browser-vm = nixpkgs.lib.nixosSystem {
        inherit system;
        specialArgs.captchaAssistPinned = captcha-assist;
        modules = [
          "${nixpkgs}/nixos/modules/virtualisation/qemu-vm.nix"
          ./configuration.nix
        ];
      };

      packages.${system}.default = self.nixosConfigurations.browser-vm.config.system.build.vm;
    };
}
