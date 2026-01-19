#!/bin/bash
# Integration setup script for voxdrop + PDF/UA service
#
# Run this script from the voxdrop project root:
#   bash pdfua-service/integration/voxdrop/setup.sh

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VOXDROP_ROOT="$(pwd)"
PDFUA_DIR="$VOXDROP_ROOT/pdfua-service"

echo "================================================"
echo "  voxdrop + PDF/UA Service Integration Setup"
echo "================================================"
echo ""

# Check if we're in voxdrop root
if [ ! -f "docker-compose.yml" ] || [ ! -d "client" ] || [ ! -d "server" ]; then
    echo "ERROR: Please run this script from the voxdrop project root."
    echo "       Expected: docker-compose.yml, client/, server/ directories"
    exit 1
fi

# Check if pdfua-service exists
if [ ! -d "$PDFUA_DIR" ]; then
    echo "Cloning barrierefreies-pdf repository..."
    git clone https://github.com/Fliegenbart/barrierefreies-pdf.git pdfua-service
fi

echo ""
echo "1. Copying docker-compose overlay..."
cp "$PDFUA_DIR/integration/voxdrop/docker-compose.pdfua.yml" "$VOXDROP_ROOT/"
echo "   -> docker-compose.pdfua.yml"

echo ""
echo "2. Copying backend routes..."
cp "$PDFUA_DIR/integration/voxdrop/pptx-routes.ts" "$VOXDROP_ROOT/server/"
echo "   -> server/pptx-routes.ts"

echo ""
echo "3. Installing additional npm dependencies..."
cd "$VOXDROP_ROOT/server"
npm install --save form-data node-fetch@2
npm install --save-dev @types/node-fetch
cd "$VOXDROP_ROOT"

echo ""
echo "================================================"
echo "  Setup Complete!"
echo "================================================"
echo ""
echo "Next steps:"
echo ""
echo "1. Edit server/routes.ts and add:"
echo ""
echo "   import { registerPptxRoutes } from './pptx-routes';"
echo ""
echo "   // In setupRoutes function:"
echo "   registerPptxRoutes(app);"
echo ""
echo "2. Update client/src/pages/tools.tsx with the component from:"
echo "   pdfua-service/integration/voxdrop/tools-pptx-component.tsx"
echo ""
echo "3. Start the services:"
echo "   docker-compose -f docker-compose.yml -f docker-compose.pdfua.yml up -d"
echo ""
echo "4. Check health:"
echo "   curl http://localhost:8001/health"
echo ""
