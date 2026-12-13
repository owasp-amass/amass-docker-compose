This directory is where the export-files service writes the files that
other tools read: `docker compose run --rm export-files nmap -d owasp.org
-o owasp.xml` writes output/owasp.xml. Everything here but this file is
ignored by git.
