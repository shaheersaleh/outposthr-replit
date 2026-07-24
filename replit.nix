{ pkgs }:
{
  deps = [
    pkgs.nodejs_22
    pkgs.python312
    pkgs.python312Packages.pip
    pkgs.tesseract
    pkgs.fontconfig
    pkgs.cacert
  ];
}
