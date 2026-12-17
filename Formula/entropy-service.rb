class EntropyService < Formula
  desc "Self-hosted random data server and analysis client"
  homepage "https://github.com/fantuz/entropy-service"
  version "2.14.1"
  license "MIT"

  depends_on "gtk4"
  depends_on :macos
  depends_on "pygobject3"

  on_arm do
    url "https://github.com/fantuz/entropy-service/releases/download/v2.14.1/entropy-service_2.14.1_darwin_arm64.tar.gz"
    sha256 "b92ab80f064a42a52440a7d025306156db0ba8d4a6438109d84b464ea3547549"
  end

  on_intel do
    url "https://github.com/fantuz/entropy-service/releases/download/v2.14.1/entropy-service_2.14.1_darwin_amd64.tar.gz"
    sha256 "6337199baf1d4e25d1e4abbb2852d5149d916c314520dda3711545c5e952fa78"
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
