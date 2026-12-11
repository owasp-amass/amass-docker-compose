@echo off
rem Copyright (c) by Jeff Foley 2017-2026. All rights reserved.
rem Use of this source code is governed by Apache 2 LICENSE in the LICENSE file.
rem SPDX-License-Identifier: Apache-2.0
rem amass (Windows cmd): runs the Amass command line in this Compose project's
rem services; the logic is cross-platform Python in scripts\amass.py.
where python >nul 2>nul && (python "%~dp0..\scripts\amass.py" %*) || (py "%~dp0..\scripts\amass.py" %*)
