OpenCV frontal-face geometry proposal bundled with Retouch Lab 2.0.38.
This is NOT a skin mask, retouch model or authorization to change face pixels.
Existing semantic and ownership guards still run after this geometry proposal.

Source: OpenCV 4.11.0, immutable commit
31b0eeea0b44b370fd0712312df4214d4ae1b158
https://github.com/opencv/opencv/blob/31b0eeea0b44b370fd0712312df4214d4ae1b158/data/haarcascades/haarcascade_frontalface_default.xml
File: haarcascade_frontalface_default.xml
Size: 930127 bytes
SHA-256: 0f7d4527844eb514d4a4948e822da90fbb16a34a0bbbbc6adc6498747a5aafb0

Original file and embedded license are retained without modification.
Python reads the pinned XML from this folder, then OpenCV parses its CONTENT
with FILE_STORAGE_MEMORY. No filename is passed to OpenCV. Nothing is copied
to cv2/data or site-packages; no temporary photo/model files are created.

Original embedded license and attribution follow:

    Stump-based 24x24 discrete(?) adaboost frontal face detector.
    Created by Rainer Lienhart.

////////////////////////////////////////////////////////////////////////////////////////

  IMPORTANT: READ BEFORE DOWNLOADING, COPYING, INSTALLING OR USING.

  By downloading, copying, installing or using the software you agree to this license.
  If you do not agree to this license, do not download, install,
  copy or use the software.


                        Intel License Agreement
                For Open Source Computer Vision Library

 Copyright (C) 2000, Intel Corporation, all rights reserved.
 Third party copyrights are property of their respective owners.

 Redistribution and use in source and binary forms, with or without modification,
 are permitted provided that the following conditions are met:

   * Redistribution's of source code must retain the above copyright notice,
     this list of conditions and the following disclaimer.

   * Redistribution's in binary form must reproduce the above copyright notice,
     this list of conditions and the following disclaimer in the documentation
     and/or other materials provided with the distribution.

   * The name of Intel Corporation may not be used to endorse or promote products
     derived from this software without specific prior written permission.

 This software is provided by the copyright holders and contributors "as is" and
 any express or implied warranties, including, but not limited to, the implied
 warranties of merchantability and fitness for a particular purpose are disclaimed.
 In no event shall the Intel Corporation or contributors be liable for any direct,
 indirect, incidental, special, exemplary, or consequential damages
 (including, but not limited to, procurement of substitute goods or services;
 loss of use, data, or profits; or business interruption) however caused
 and on any theory of liability, whether in contract, strict liability,
 or tort (including negligence or otherwise) arising in any way out of
 the use of this software, even if advised of the possibility of such damage.
