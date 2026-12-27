cask "entropy-service" do
  arch arm: "arm64", intel: "amd64"

  version "2.16.1"
  sha256 arm:   "86f31a57127eb50af43227b44b9936fa951c97670d93928d96f99040b507efd1",
         intel: "2b9294eb1092767c0f8fafcff30d022e33acc774d8b53f0064e29b4061dff596"

  url "https://github.com/fantuz/entropy-service/releases/download/v#{version}/entropy-service_#{version}_darwin_#{arch}_gui.dmg"
  name "Entropy Service"
  desc "Local random data server and client monitors"
  homepage "https://github.com/fantuz/entropy-service"

  depends_on macos: ">= :monterey"

  app "Entropy Server.app"
  app "Entropy Client.app"

  caveats <<~EOS
    The native windows need macOS 15 or later and no other Homebrew package.
    On macOS 12-14, and for the advanced GTK mode on any version, also run:
      brew install gtk4 pygobject3
  EOS
end
