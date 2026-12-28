cask "entropy-service" do
  arch arm: "arm64", intel: "amd64"

  version "2.18.0"
  sha256 arm:   "d424de3e0b861eba174051cdb9188dec24cb464350ab2a86a9de2806b0693d8a",
         intel: "2921cbc69c4cf8f59e9d18a94f97393bd79a0fd2b0dec3a93f454db314e8abf0"

  url "https://github.com/fantuz/entropy-service/releases/download/v#{version}/entropy-service_#{version}_darwin_#{arch}_gui.dmg"
  name "Entropy Service"
  desc "Local random data server and client monitors"
  homepage "https://github.com/fantuz/entropy-service"

  depends_on macos: :sequoia

  app "Entropy Server.app"
  app "Entropy Client.app"
end
