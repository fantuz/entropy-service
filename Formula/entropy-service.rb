class EntropyService < Formula
  desc "Self-hosted random data server and analysis client"
  homepage "https://github.com/fantuz/entropy-service"
  version "2.18.0"
  license "MIT"

  depends_on :macos

  on_arm do
    url "https://github.com/fantuz/entropy-service/releases/download/v2.18.0/entropy-service_2.18.0_darwin_arm64.tar.gz"
    sha256 "b9112bb250e208bbcebb162da8652a299b80ae24b788d227aafe3243360602c1"
  end

  on_intel do
    url "https://github.com/fantuz/entropy-service/releases/download/v2.18.0/entropy-service_2.18.0_darwin_amd64.tar.gz"
    sha256 "88987af429beee4cf389ffdd4eb2c90f0906e8eafa1fa9fc9ac351b02f0024f3"
  end

  def install
    bin.install "entropy-server", "entropy-client"
    doc.install "docs/macos.md", "WORDLIST_NOTICES.txt", "QUANTIS_NOTICES.txt"
  end

  test do
    %w[server client].each do |role|
      utility = bin/"entropy-#{role}"
      assert_equal role, JSON.parse(shell_output("#{utility} -describe-json")).fetch("role")
      refute_path_exists bin/"entropy-#{role}-gui"
    end
  end
end
