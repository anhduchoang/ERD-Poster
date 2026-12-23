#!/bin/bash
# Stop and remove the background jobs. Your folder ~/EducationalResearchDigest (data, photos,
# settings) is kept; delete it yourself if you no longer want it.
LABEL="com.educationalresearchdigest"
for j in studio scan cfp publish; do
  launchctl bootout "gui/$(id -u)/$LABEL.$j" 2>/dev/null || true
  rm -f "$HOME/Library/LaunchAgents/$LABEL.$j.plist"
done
echo "Background jobs removed. Your data is still in ${ERD_HOME:-$HOME/EducationalResearchDigest}."
echo "Saved Facebook details stay in the Keychain until you run:  ~/EducationalResearchDigest/digest secret delete FB_PAGE_TOKEN"
