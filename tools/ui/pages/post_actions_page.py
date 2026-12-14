"""Post URL actions (read/like/comment/share) and member post scraper."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from lib.facebook_engine import (
    comment_on_post,
    extract_post_details,
    get_dialog,
    like_post,
    save_post_to_sqlite,
    scrape_user_group_posts,
    share_post,
)
from tools.ui.pages._common import make_card, page_title, scrollable


class PostActionsPage(QWidget):
    """Two cards: post URL actions and the group-member scraper."""

    def __init__(self, ctx) -> None:
        super().__init__()
        self.ctx = ctx

        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)
        layout.addWidget(page_title(
            "Post Actions",
            "Open a post URL to read, like, comment on or share it; or scrape a group member's posts.",
        ))

        # -------------------------------------------------------- post actions
        card, body = make_card("Post URL actions")

        url_row = QHBoxLayout()
        url_row.addWidget(QLabel("Post URL:"))
        self.post_url_edit = QLineEdit()
        self.post_url_edit.setPlaceholderText("https://www.facebook.com/…/posts/…")
        url_row.addWidget(self.post_url_edit, stretch=1)
        body.addLayout(url_row)

        button_row = QHBoxLayout()
        read_button = QPushButton("Read & save post")
        read_button.setObjectName("primaryButton")
        read_button.clicked.connect(self.read_post)
        button_row.addWidget(read_button)
        like_button = QPushButton("Like")
        like_button.clicked.connect(self.like_post)
        button_row.addWidget(like_button)
        button_row.addStretch(1)
        body.addLayout(button_row)

        comment_row = QHBoxLayout()
        comment_row.addWidget(QLabel("Comment:"))
        self.comment_edit = QLineEdit()
        comment_row.addWidget(self.comment_edit, stretch=1)
        comment_button = QPushButton("Comment")
        comment_button.clicked.connect(self.comment)
        comment_row.addWidget(comment_button)
        body.addLayout(comment_row)

        share_row = QHBoxLayout()
        share_row.addWidget(QLabel("Share text:"))
        self.share_edit = QLineEdit()
        share_row.addWidget(self.share_edit, stretch=1)
        share_button = QPushButton("Share")
        share_button.clicked.connect(self.share)
        share_row.addWidget(share_button)
        body.addLayout(share_row)

        self.posts_db_label = QLabel("")
        self.posts_db_label.setObjectName("muted")
        self.posts_db_label.setWordWrap(True)
        body.addWidget(self.posts_db_label)
        layout.addWidget(card)

        # ------------------------------------------------------- member scraper
        card2, body2 = make_card("Member post scraper")
        member_row = QHBoxLayout()
        member_row.addWidget(QLabel("Group member URL:"))
        self.member_url_edit = QLineEdit()
        self.member_url_edit.setPlaceholderText("https://www.facebook.com/groups/<group>/user/<id>/")
        member_row.addWidget(self.member_url_edit, stretch=1)
        body2.addLayout(member_row)

        scrape_row = QHBoxLayout()
        scrape_row.addWidget(QLabel("Scrape:"))
        self.scrape_combo = QComboBox()
        self.scrape_combo.addItems(["10 newest", "last 30 days"])
        scrape_row.addWidget(self.scrape_combo)
        scrape_button = QPushButton("Scrape user posts")
        scrape_button.setObjectName("primaryButton")
        scrape_button.clicked.connect(self.scrape_user_posts)
        scrape_row.addWidget(scrape_button)
        scrape_row.addStretch(1)
        body2.addLayout(scrape_row)
        layout.addWidget(card2)
        layout.addStretch(1)
        self.refresh_settings()

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scrollable(content))

    def refresh_settings(self) -> None:
        self.posts_db_label.setText(
            "Posts are saved to the posts database configured on the Settings page."
        )
        self.posts_db_label.setToolTip(self.ctx.settings.posts_db)

    # ---------------------------------------------------------------- helpers
    def _post_dialog(self, url: str):
        self.ctx.tasks.raise_if_cancelled()
        if not url:
            raise ValueError("Enter a Facebook post URL.")
        dialog = get_dialog(self.ctx.browser.driver, url, self.ctx.logs)
        if dialog is None:
            raise RuntimeError("Post dialog was not found.")
        return dialog

    def _submit(self, label: str, task, success_status=None) -> None:
        self.ctx.tasks.submit(label, task, success_status=success_status, requires_browser=True)

    # ----------------------------------------------------------------- actions
    def read_post(self) -> None:
        if not self.ctx.require_browser(self, "reading a post"):
            return
        url = self.post_url_edit.text().strip()
        posts_db = self.ctx.settings.posts_db

        def task():
            post = extract_post_details(self._post_dialog(url), url)
            save_post_to_sqlite(post, posts_db)
            self.ctx.logs("Post text:\n" + post["message"])
            self.ctx.logs(f"Saved post {post.get('post_id') or url} to {posts_db}")

        self._submit("Read and save post", task)

    def like_post(self) -> None:
        if not self.ctx.require_browser(self, "liking a post"):
            return
        url = self.post_url_edit.text().strip()

        def task():
            like_post(self._post_dialog(url))
            self.ctx.logs("Like action completed.")

        self._submit("Like post", task)

    def comment(self) -> None:
        if not self.ctx.require_browser(self, "commenting on a post"):
            return
        url = self.post_url_edit.text().strip()
        text = self.comment_edit.text().strip()
        if not text:
            QMessageBox.warning(self, "Missing comment", "Enter comment text.")
            return

        def task():
            comment_on_post(self._post_dialog(url), text)
            self.ctx.logs("Comment sent.")

        self._submit("Comment on post", task)

    def share(self) -> None:
        if not self.ctx.require_browser(self, "sharing a post"):
            return
        url = self.post_url_edit.text().strip()
        text = self.share_edit.text().strip()
        if not text:
            QMessageBox.warning(self, "Missing share text", "Enter text to add when sharing.")
            return

        def task():
            share_post(self._post_dialog(url), text)
            self.ctx.logs("Share completed.")

        self._submit("Share post", task)

    def scrape_user_posts(self) -> None:
        if not self.ctx.require_browser(self, "scraping member posts"):
            return
        url = self.member_url_edit.text().strip()
        if not url:
            QMessageBox.warning(self, "Missing URL", "Enter a Facebook group member URL.")
            return
        browser = self.ctx.browser
        option = self.scrape_combo.currentText()
        posts_db = self.ctx.settings.posts_db

        def task():
            return scrape_user_group_posts(
                browser.driver, url, option, posts_db, self.ctx.logs
            )

        self._submit("Scrape group member posts", task)
