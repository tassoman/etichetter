# Translation workflow.
#
# Contributors only edit the .po files under locales/. The .mo files are
# compiled automatically at bot startup (see app/i18n.py), so they are not
# tracked by git.
#
#   make i18n-extract   refresh locales/messages.pot from the source code
#   make i18n-update    merge new msgids into every existing .po
#   make i18n-compile   compile every .po to .mo (also done at startup)
#   make i18n-check     report untranslated/fuzzy entries, fail if any

PYBABEL ?= bin/pybabel
LOCALES_DIR ?= locales
LANGUAGES ?= it

# Only the application sources are scanned: the in-tree virtualenv (lib/, bin/)
# must never be walked.
SOURCES ?= app bot.py

.PHONY: i18n-extract i18n-update i18n-compile i18n-check

i18n-extract:
	$(PYBABEL) extract -F babel.cfg -k _ -k ngettext:1,2 \
		--project=Etichetter --copyright-holder=Etichetter \
		-o $(LOCALES_DIR)/messages.pot $(SOURCES)

i18n-update: i18n-extract
	$(PYBABEL) update -D messages -i $(LOCALES_DIR)/messages.pot \
		-o $(LOCALES_DIR)/it.po

i18n-compile:
	@for lang in $(LANGUAGES); do \
		$(PYBABEL) compile -i $(LOCALES_DIR)/$$lang.po \
			-o $(LOCALES_DIR)/$$lang.mo --statistics || exit 1; \
	done

i18n-check:
	@for lang in $(LANGUAGES); do \
		$(PYBABEL) compile -i $(LOCALES_DIR)/$$lang.po \
			-o $(LOCALES_DIR)/$$lang.mo --statistics --use-fuzzy || exit 1; \
	done
	@echo "Check $(LOCALES_DIR)/*.po for untranslated or fuzzy entries."
