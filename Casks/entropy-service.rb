cask "entropy-service" do
  arch arm: "arm64", intel: "amd64"

  version "2.17.0"
  sha256 arm:   "cbdc86f04e9d42899df760890eebce8f792b72f18b2ce90ef1c8c7b62720e70b",
         intel: "2fdb96d4a8370952cf1865067b24d28cd3ebe3bfd5c34b74823e0d659d5a419c"

  url "https://github.com/fantuz/entropy-service/releases/download/v#{version}/entropy-service_#{version}_darwin_#{arch}_gui.dmg"
  name "Entropy Service"
  desc "Local random data server and client monitors"
  homepage "https://github.com/fantuz/entropy-service"

  depends_on macos: :monterey

  app "Entropy Server.app"
  app "Entropy Client.app"

  caveats <<~EOS
    The native windows need macOS 15 or later and no other Homebrew package.
    On macOS 12-14, and for the advanced GTK mode on any version, also run:
      brew install gtk4 pygobject3
  EOS
end
