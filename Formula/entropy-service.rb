class EntropyService < Formula
  desc "Self-hosted random data server and analysis client"
  homepage "https://github.com/fantuz/entropy-service"
  version "2.13.1"
  license "MIT"

  depends_on "gtk4"
  depends_on :macos
  depends_on "pygobject3"

  on_arm do
    url "https://github.com/fantuz/entropy-service/releases/download/v2.13.1/entropy-service_2.13.1_darwin_arm64.tar.gz"
    sha256 "c7279ca351e4a3354c9b889d8b87150648f6f4485a99a3cf007a5dbd598d853e"
  end

  on_intel do
    url "https://github.com/fantuz/entropy-service/releases/download/v2.13.1/entropy-service_2.13.1_darwin_amd64.tar.gz"
    sha256 "bf46aa7cfe6a1f3a2414b9a726a861c9ba00e7ec1daeed9fe2f0e27d79988512"
  end

  def install
    libexec.install "entropy-gui", "entropy-gui-macos", "entropy_gui"
    %w[server client].each do |role|
      utility = "entropy-#{role}"
      libexec.install utility
      bin.install_symlink libexec/utility
      (bin/"#{utility}-gui").write <<~SH
        #!/bin/sh
        export PYTHONDONTWRITEBYTECODE=1
        export PATH="#{HOMEBREW_PREFIX}/bin:$PATH"
        exec "#{opt_libexec}/entropy-gui-macos" --view #{role} "$@"
      SH
      (bin/"#{utility}-gui").chmod 0755
    end
    doc.install "docs/macos.md", "docs/desktop-gui.md", "WORDLIST_NOTICES.txt", "QUANTIS_NOTICES.txt"
  end

  test do
    # Importing GTK can initialize the macOS display. CI exercises the
    # installed GUI from a desktop session after this sandboxed CLI test.
    assert_predicate libexec/"entropy-gui-macos", :executable?
    assert_predicate libexec/"entropy_gui/app.py", :file?
    %w[server client].each do |role|
      utility = bin/"entropy-#{role}"
      assert_equal role, JSON.parse(shell_output("#{utility} -describe-json")).fetch("role")
      assert_predicate bin/"entropy-#{role}-gui", :executable?
    end
  end
end
